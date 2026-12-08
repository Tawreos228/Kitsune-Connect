import json
import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

import app
import engine


class ServerSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.state = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for key, value in (("state_dir", self.state), ("is_admin", False), ("core_version", None)):
            self.stack.enter_context(patch.object(engine, key, return_value=value))
        self.stack.enter_context(patch.object(app.Backend, "_clean_leftover_system_proxy", new=lambda _: None))
        self.stack.enter_context(patch.object(app.Backend, "_clean_leftover_awg_tunnels", new=lambda _: None))
        self.backend = app.Backend()

    def profile(self, credential, **extra):
        return self.backend._make_server({
            "protocol": "vless", "address": "example.invalid", "port": 443,
            "name": "DE test profile", "uuid": credential, **extra,
        })

    def wait_for(self, condition):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            self.qt.processEvents()
            if condition():
                return
            time.sleep(0.005)
        self.fail("Timed out waiting for Qt signal")

    def test_migrates_legacy_names_and_persists_distinct_selection(self):
        first, second = self.profile("first"), self.profile("second")
        del first["id"], second["id"]
        state = self.state / "groups.json"
        state.write_text(json.dumps({
            "groups": [{"name": "Manual", "servers": [first, second]}],
            "server": self.backend._server_label(first),
        }), encoding="utf-8")

        backend = app.Backend()
        first, second = backend.servers
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(backend.serverId, first["id"])
        backend.selectServer(second["id"])
        self.assertEqual(app.Backend()._selected_server()["uuid"], "second")

    def test_refresh_matches_full_configuration_and_preserves_selection(self):
        first = self.profile("same", transport="ws", path="/first")
        second = self.profile("same", transport="ws", path="/second")
        self.assertEqual(self.backend._append_group_servers([first, second]), 2)
        self.backend.selectServer(second["id"])

        fresh = self.backend._reconcile_subscription_servers([first, second], [
            self.profile("same", transport="ws", path="/second"),
            self.profile("same", transport="ws", path="/first"),
        ])
        self.backend._replace_group_servers(fresh)
        self.assertEqual(self.backend.serverId, second["id"])
        self.assertEqual([server["id"] for server in fresh], [second["id"], first["id"]])

    def test_switch_uses_launch_order_and_only_reports_acknowledged_switch(self):
        first, second = self.profile("first"), self.profile("second")
        backend = self.backend
        backend._replace_group_servers([first, second])
        backend._set_session_servers([first, second])
        backend._status = "connected"
        backend._replace_group_servers([second, first])
        attempted, release = Event(), Event()
        targets, notices = [], []

        def select(target):
            targets.append(target)
            attempted.set()
            self.assertTrue(release.wait(2))
            return False

        self.addCleanup(release.set)
        backend._core = SimpleNamespace(control=SimpleNamespace(select=select))
        backend.notify.connect(lambda text, kind: notices.append(kind))
        backend._refresh_active_ping = Mock()
        backend.selectServer(second["id"])
        self.assertTrue(attempted.wait(2))
        self.assertEqual(targets, ["srv-1"])
        self.assertEqual(backend.serverId, first["id"])
        self.assertEqual(notices, [])
        release.set()
        self.wait_for(lambda: notices == ["error"])
        self.assertEqual(backend.serverId, first["id"])

        backend._core.control.select = Mock(return_value=True)
        backend.selectServer(second["id"])
        self.wait_for(lambda: notices == ["error", "success"])
        self.assertEqual(backend.serverId, second["id"])
        backend._core.control.select.assert_called_once_with("srv-1")

    def test_speedtest_skips_awg_and_failed_selector_and_uses_original_profile(self):
        first, second = self.profile("first"), self.profile("second")
        awg = self.profile("awg", protocol="wireguard", wgKey="fixture", jc=1)
        backend = self.backend
        backend._replace_group_servers([first, second, awg])
        other = self.profile("other")
        backend._groups.append({"id": "another-group", "name": "Other", "servers": [other]})
        ready, release = Event(), Event()
        self.addCleanup(release.set)
        stages = []

        def select(target):
            stages.append(target)
            if target == "srv-0":
                ready.set()
                self.assertTrue(release.wait(2))
                return False
            return True

        core = Mock()
        core.control.traffic.return_value = (0, 0)
        core.control.select.side_effect = select
        self.stack.enter_context(patch.object(engine, "Core", return_value=core))
        self.stack.enter_context(patch.object(engine, "_free_loopback_port", return_value=31199))
        self.stack.enter_context(patch.object(engine, "port_listening", return_value=True))
        speed = self.stack.enter_context(patch.object(engine, "speedtest_via_proxy", return_value={"mbps": 4.5}))
        backend.speedtestAll()
        self.assertTrue(ready.wait(2))
        backend._replace_group_servers([awg, second, first])
        backend.setCurrentGroup(1)
        release.set()
        self.wait_for(lambda: not backend._speedtest_running)
        self.assertEqual(stages, ["srv-0", "srv-1"])
        profiles, config = core.start.call_args.args
        self.assertEqual([profile["id"] for profile in profiles], [first["id"], second["id"]])
        self.assertEqual(config["portMixed"], 31199)
        speed.assert_called_once()
        core.stop.assert_called_once()
        self.assertEqual(second["speedMbps"], 4.5)
        self.assertNotIn("speedMbps", first)
        self.assertNotIn("speedMbps", other)

    def test_quit_waits_for_in_progress_speedtest_launch_and_stops_child(self):
        backend = self.backend
        backend._replace_group_servers([self.profile("first")])
        core = Mock()
        started, allow_start, stopped = Event(), Event(), Event()
        core.start.side_effect = lambda *a: (started.set(), allow_start.wait(2))
        self.addCleanup(allow_start.set)
        self.stack.enter_context(patch.object(engine, "Core", return_value=core))
        self.stack.enter_context(patch.object(engine, "_free_loopback_port", return_value=31199))
        speed = self.stack.enter_context(patch.object(engine, "speedtest_via_proxy"))

        def quit_speedtest():
            backend._stop_speedtest_on_exit()
            stopped.set()

        backend.speedtestAll()
        self.assertTrue(started.wait(2))
        shutting_down = Thread(target=quit_speedtest)
        shutting_down.start()
        self.wait_for(lambda: backend._speedtest_cancel)
        self.assertFalse(stopped.is_set())
        allow_start.set()
        shutting_down.join(2)
        self.assertTrue(stopped.is_set())
        self.wait_for(lambda: not backend._speedtest_running)
        core.stop.assert_called_once()
        speed.assert_not_called()

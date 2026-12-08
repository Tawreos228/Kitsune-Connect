import json
import os
import ssl
import subprocess
import tempfile
import unittest
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

import app
import engine


class SubscriptionEngineTests(unittest.TestCase):
    def test_https_uses_system_trust_and_rejects_downgrade(self):
        response = MagicMock()
        response.read.return_value = b"sample"
        response.headers = {"Profile-Update-Interval": "12"}
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        url = "https://example.invalid/subscription"
        with patch.object(urllib.request, "build_opener", return_value=opener) as factory:
            self.assertEqual(engine.fetch_subscription(url), ("sample", {"profile-update-interval": "12"}))

        handlers = factory.call_args.args
        https = next(h for h in handlers if isinstance(h, urllib.request.HTTPSHandler))
        self.assertTrue(https._context.check_hostname)
        self.assertEqual(https._context.verify_mode, ssl.CERT_REQUIRED)
        redirect = next(h for h in handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
        source = urllib.request.Request(url)
        self.assertIsNone(redirect.redirect_request(source, None, 302, "", {}, "http://example.invalid/"))
        self.assertIsNotNone(redirect.redirect_request(source, None, 302, "", {}, "https://example.invalid/"))

    def test_simultaneous_config_checks_use_different_files_and_clean_up(self):
        pending = Barrier(2)
        files = []

        def fake_check(args, **kwargs):
            path = Path(args[-1])
            files.append(path)
            pending.wait(timeout=3)
            return subprocess.CompletedProcess(args, 0, stdout=path.read_text("utf-8"), stderr="")

        with patch.object(subprocess, "run", side_effect=fake_check):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(engine.check_config, [{"sample": 1}, {"sample": 2}]))
        self.assertEqual([(ok, json.loads(msg)) for ok, msg in results],
                         [(True, {"sample": 1}), (True, {"sample": 2})])
        self.assertEqual(len(set(files)), 2)
        self.assertTrue(all(not path.exists() for path in files))

    def test_validation_timeout_cleans_up(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("sing-box", 15)) as check:
            ok, _ = engine.check_config({})
        self.assertFalse(ok)
        self.assertEqual(check.call_args.kwargs["timeout"], 15)
        self.assertFalse(Path(check.call_args.args[0][-1]).exists())


class SubscriptionBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        self.state_path = Path(state) / "groups.json"
        self.state_path.write_text(json.dumps({
            "groups": [
                {"name": "Manual", "servers": []},
                {"name": "First", "url": "https://example.invalid/first", "servers": []},
                {"name": "Second", "url": "https://example.invalid/second", "servers": []},
            ],
        }), encoding="utf-8")
        self.enterContext(patch.object(engine, "state_dir", return_value=Path(state)))
        self.enterContext(patch.object(engine, "firewall_unblock_all", return_value=True))
        self.enterContext(patch.object(engine, "core_version", return_value=None))
        self.enterContext(patch.object(app.Backend, "_clean_leftover_system_proxy", new=lambda _: None))
        self.enterContext(patch.object(app.Backend, "_clean_leftover_awg_tunnels", new=lambda _: None))
        self.backend = app.Backend()
        self.backend.pingAll = lambda: None

    def server(self, address):
        return self.backend._make_server({
            "protocol": "vless", "address": address, "port": 443,
            "uuid": "00000000-0000-4000-8000-000000000001",
        })

    def test_deleted_subscription_response_leaves_next_group_unchanged(self):
        first_id = self.backend._groups[1]["id"]
        second_id = self.backend._groups[2]["id"]
        cancelled = Event()
        self.backend._sub_requests[first_id] = ("old", cancelled)
        self.backend.setCurrentGroup(2)
        self.backend.removeGroup(1)
        self.backend._on_sub_done(first_id, "old", [self.server("old.example.invalid")], True, 0, 0)
        self.assertTrue(cancelled.is_set())
        self.assertEqual(self.backend._currentGroup, 1)
        self.assertEqual(self.backend._groups[1]["id"], second_id)
        self.assertEqual(self.backend._groups[1]["servers"], [])

    def test_only_latest_response_updates_group_even_after_index_changes(self):
        second_id = self.backend._groups[2]["id"]
        self.backend._sub_requests[second_id] = ("newest", Event())
        self.backend.removeGroup(1)
        self.backend._on_sub_done(second_id, "older", [self.server("old.example.invalid")], True, 0, 0)
        self.assertEqual(self.backend._groups[1]["servers"], [])
        self.backend._on_sub_done(second_id, "newest", [self.server("new.example.invalid")], True, 0, 12)
        self.assertEqual(self.backend._groups[1]["servers"][0]["address"], "new.example.invalid")
        self.assertEqual(self.backend._groups[1]["profileUpdateInterval"], 12)
        saved = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["groups"][1]["id"], second_id)
        self.assertNotIn(second_id, self.backend._sub_requests)

    def test_ping_does_not_restore_removed_servers_or_truncate_new_ones(self):
        group = self.backend._groups[2]
        previous = self.server("previous.example.invalid")
        first = self.server("first.example.invalid")
        second = self.server("second.example.invalid")
        group["servers"] = [first, second]
        self.backend._on_ping_all(group["id"], {
            previous["id"]: (previous, 10),
            second["id"]: (second, 82),
        })
        servers = self.backend._groups[2]["servers"]
        self.assertEqual([server["id"] for server in servers], [first["id"], second["id"]])
        self.assertEqual(servers[0]["ping"], first["ping"])
        self.assertEqual(servers[1]["ping"], 82)

    def test_editing_a_profile_invalidates_an_in_flight_ping(self):
        group = self.backend._groups[2]
        old = self.server("old.example.invalid")
        edited = {**old, "address": "new.example.invalid"}
        group["servers"] = [edited]
        self.backend._on_ping_all(group["id"], {old["id"]: (old, 82)})
        self.assertEqual(self.backend._groups[2]["servers"], [edited])


if __name__ == "__main__":
    unittest.main()

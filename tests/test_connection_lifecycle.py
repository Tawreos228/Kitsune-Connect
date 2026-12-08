import os
import tempfile
import time
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

import app
import engine
import win_proxy


class ConnectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(engine, "state_dir", return_value=directory))
        stack.enter_context(patch.object(engine, "core_version", return_value=None))
        stack.enter_context(patch.object(engine, "is_admin", return_value=True))
        stack.enter_context(patch.object(engine, "firewall_unblock_all", return_value=True))
        stack.enter_context(patch.object(engine, "awg_list_kitsune_tunnels", return_value=[]))
        stack.enter_context(patch.object(engine, "port_listening", return_value=False))
        self.backend = app.Backend()
        self.backend._set_system_proxy = Mock(return_value=True)
        self.backend._refresh_exit_ip = Mock()
        self.backend._queue_session_sample = Mock()
        self.backend._mode = "proxy"
        self.addCleanup(self.backend.disconnectVpn)

    def profiles(self, protocol="vless", **other):
        profile = self.backend._make_server({
            "protocol": protocol, "address": "example.invalid", "port": 443, **other,
        })
        self.backend._replace_group_servers([profile])
        return profile

    def test_waits_for_verified_readiness_and_ignores_stale_sample(self):
        b = self.backend
        self.profiles()
        b._core = SimpleNamespace(control=None, start=Mock(), stop=Mock(), running=lambda: True)
        b._begin_connect()
        generation = b._connection_generation
        b._on_session_sample(generation, (True, None, False, None, ""))
        self.assertEqual(b.status, "connecting")
        b._set_system_proxy.assert_not_called()
        b.disconnectVpn()
        b._begin_connect()
        b._on_session_sample(generation, (True, None, True, 50, ""))
        self.assertEqual(b.status, "connecting")
        b._on_session_sample(b._connection_generation, (True, (0, 0), True, 0, ""))
        self.assertEqual(b.status, "connected")
        b._set_system_proxy.assert_called_with(True, b._session_port)

    def test_kill_switch_holds_after_drop_and_explicit_disconnect_releases_it(self):
        b = self.backend
        b._status = "connected"
        b._kill_switch = True
        with patch.object(engine, "firewall_block_all_outbound", return_value=True):
            b._handle_unexpected_drop()
        self.assertTrue(b.firewallBlocked)
        self.assertFalse(b._retry_timer.isActive())
        self.assertFalse(b._can_start_network_task())
        b.toggle()
        self.assertFalse(b.firewallBlocked)

    def test_tray_connect_action_respects_firewall_block(self):
        b = self.backend
        b._begin_connect = Mock()
        b._firewall_blocked = True
        try:
            b.connectVpn()
            b._begin_connect.assert_not_called()
        finally:
            b._firewall_blocked = False
        b.connectVpn()
        b._begin_connect.assert_called_once_with()

    def test_reconnect_restarts_awg_and_cancel_removes_its_service(self):
        b = self.backend
        profile = self.profiles("wireguard", jc=1, wgKey="synthetic", peerKey="synthetic")
        with (
            patch.object(engine, "awg_available", return_value=True),
            patch.object(engine, "awg_install_tunnel", return_value=(True, "")) as install,
            patch.object(engine, "awg_uninstall_tunnel", return_value=(True, "")) as uninstall,
        ):
            b._begin_connect()
            name = b._awg_tunnel_name
            self.assertTrue(name)
            b._on_session_sample(b._connection_generation, (True, (0, 0), True, None, ""))
            b._handle_unexpected_drop()
            self.assertTrue(b._retry_timer.isActive())
            b._retry_timer.stop()
            b._reconnect_now()
            self.assertEqual(b._awg_tunnel_name, name)
            self.assertEqual(b._retry_profile_id, profile["id"])
            self.assertEqual(install.call_count, 2)
            b.toggle()
            self.assertIsNone(b._awg_tunnel_name)
            self.assertEqual(uninstall.call_count, 2)

    def test_reconnect_counts_failures_to_the_limit(self):
        b = self.backend
        profile = self.profiles()
        b._core = SimpleNamespace(control=None, start=Mock(side_effect=RuntimeError("test")),
                                  stop=Mock(), running=lambda: False)
        b._retry_servers = [profile]
        b._retry_profile_id = profile["id"]
        b._connected_at = time.monotonic()
        b._schedule_reconnect()
        for _ in range(b._RECONNECT_MAX):
            self.assertTrue(b._retry_timer.isActive())
            b._retry_timer.stop()
            b._reconnect_now()
        self.assertFalse(b._retry_timer.isActive())
        self.assertEqual(b._core.start.call_count, b._RECONNECT_MAX)
        self.assertEqual(b.status, "disconnected")


class SystemProxyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.journal = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "proxy.json"
        self.settings = {"ProxyEnable": (1, win_proxy.winreg.REG_DWORD),
                         "ProxyServer": ("127.0.0.1:7777", win_proxy.winreg.REG_SZ)}

        def query(_, name):
            if name not in self.settings:
                raise FileNotFoundError(name)
            return self.settings[name]

        def set_value(_, name, reserved, kind, value):
            self.settings[name] = (value, kind)

        def delete(_, name):
            if self.settings.pop(name, None) is None:
                raise FileNotFoundError(name)

        for operation, method in (("OpenKey", lambda *args: nullcontext(None)), ("QueryValueEx", query),
                                  ("SetValueEx", set_value), ("DeleteValue", delete)):
            stack.enter_context(patch.object(win_proxy.winreg, operation, side_effect=method))
        stack.enter_context(patch.object(win_proxy.SystemProxy, "_notify"))
        self.proxy = win_proxy.SystemProxy(self.journal)

    def test_restores_prior_local_proxy_even_with_new_controller(self):
        original = dict(self.settings)
        self.proxy.enable(2080)
        self.assertTrue(self.journal.is_file())
        win_proxy.SystemProxy(self.journal).restore()
        self.assertEqual(self.settings, original)
        self.assertFalse(self.journal.exists())

    def test_leaves_settings_changed_by_another_program_in_place(self):
        self.proxy.enable(2080)
        self.settings["ProxyServer"] = ("127.0.0.1:8888", win_proxy.winreg.REG_SZ)
        changed = dict(self.settings)
        self.proxy.restore()
        self.assertEqual(self.settings, changed)
        self.assertFalse(self.journal.exists())

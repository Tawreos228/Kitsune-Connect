import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

import app
import engine
from kitsune.modules import external_clients, native_profiles, profiles, windows_ikev2


class SystemProfilesTests(unittest.TestCase):
    def test_windows_ikev2_uses_phonebook_and_leaves_existing_connections_alone(self):
        with (
            patch.object(windows_ikev2, "profiles", return_value={"Work profile": "connected"}),
            patch.object(windows_ikev2.subprocess, "Popen") as run,
        ):
            with self.assertRaisesRegex(RuntimeError, "already active"):
                windows_ikev2.Ikev2Session("Work profile")
            run.assert_not_called()
        dial = Mock()
        dial.poll.return_value = None
        env = {"APPDATA": r"C:\Users\Synthetic\AppData\Roaming", "SystemRoot": r"C:\Windows"}
        with (
            patch.dict(os.environ, env),
            patch.object(windows_ikev2, "profiles", side_effect=[
                {"Work profile": "disconnected"}, {"Work profile": "connected"}, {"Work profile": "disconnected"},
            ]),
            patch.object(windows_ikev2.subprocess, "Popen", return_value=dial) as run,
            patch.object(windows_ikev2.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as disconnect,
        ):
            session = windows_ikev2.Ikev2Session("Work profile")
            command = run.call_args.args[0]
            self.assertEqual(command[1], "Work profile")
            self.assertTrue(command[2].startswith("/phonebook:"))
            self.assertTrue(command[2].endswith("rasphone.pbk"))
            session.close()
            dial.terminate.assert_called_once()
            hangup = disconnect.call_args.args[0]
            self.assertTrue(hangup[0].endswith("rasphone.exe"))
            self.assertEqual(hangup[1:], ["-f", command[2].removeprefix("/phonebook:"), "-h", "Work profile"])

    def test_tailscale_validates_client_mode_and_isolates_state(self):
        raw = {"type": "tailscale", "exit_node": "100.64.0.10", "auth_key": "tskey-auth-synthetic"}
        with self.assertRaises(ValueError):
            native_profiles.import_profiles(json.dumps({**raw, "advertise_exit_node": True}))
        with self.assertRaises(ValueError):
            native_profiles.import_profiles(json.dumps({**raw, "auth_key": ""}))
        with tempfile.TemporaryDirectory() as work, patch.object(native_profiles, "state_dir", return_value=Path(work)):
            profile = native_profiles.import_profiles(json.dumps(raw))[0]
            self.assertTrue(native_profiles.starts_tunnel(profile))
            configs = [engine.gen_config({**profile, "id": identity}, {"tun": tun})
                       for identity, tun in (("one", False), ("two", True))]
            states = [Path(config["endpoints"][0]["state_directory"]) for config in configs]
            self.assertNotEqual(*states)
            for state in states:
                self.assertEqual(state.parents[1], Path(work))
            if Path(engine.core_cmd()[0]).is_file():
                for config in configs:
                    ok, message = engine.check_config(config)
                    self.assertTrue(ok, message)

    def test_windows_ikev2_opens_credential_dialog_only_for_manual_connection(self):
        env = {"APPDATA": r"C:\Users\Synthetic\AppData\Roaming", "SystemRoot": r"C:\Windows"}
        dial = Mock()
        dial.poll.return_value = windows_ikev2.ERROR_INTERACTIVE_MODE
        dialog = Mock()
        dialog.poll.return_value = None
        with (
            patch.dict(os.environ, env),
            patch.object(windows_ikev2, "profiles", return_value={"Test profile": "disconnected"}),
            patch.object(windows_ikev2.subprocess, "Popen", side_effect=[dial, dialog, dial]) as run,
        ):
            manual = windows_ikev2.Ikev2Session("Test profile")
            self.assertIsNone(manual.result())
            command = run.call_args.args[0]
            self.assertTrue(command[0].endswith("rasphone.exe"))
            self.assertEqual(command[1:2], ["-f"])
            self.assertTrue(command[2].endswith("rasphone.pbk"))
            self.assertEqual(command[3:], ["-d", "Test profile"])
            self.assertIsNone(manual.result())
            self.assertEqual(run.call_count, 2)

            retry = windows_ikev2.Ikev2Session("Test profile", allow_prompt=False)
            self.assertEqual(retry.result(), windows_ikev2.ERROR_INTERACTIVE_MODE)
            self.assertEqual(run.call_count, 3)

    @unittest.skipUnless(Path(engine.core_cmd()[0]).is_file(), "Local sing-box required")
    def test_ephemeral_core_configuration_is_not_written_to_disk(self):
        core = engine.Core()
        try:
            core.start(None, {"portMixed": engine._free_loopback_port(), "_ephemeral_config": True})
            run_dir = Path(core._runtime.name)
            self.assertTrue(core.running())
            self.assertFalse((run_dir / "config.json").exists())
        finally:
            core.stop()
        self.assertFalse(run_dir.exists())

    @unittest.skipUnless(
        Path(engine.core_cmd()[0]).is_file() and all(
            (external_clients.CORE_DIR / binary).is_file()
            for binary in ("mieru.exe", "juicity-client.exe")
        ), "Local sing-box, Mieru and Juicity required",
    )
    def test_core_starts_and_stops_both_authenticated_bridges(self):
        servers = [
            profiles.parse_link("mierus://alice:synthetic@192.0.2.1?port=443&protocol=TCP"),
            profiles.parse_link("juicity://00000000-0000-4000-8000-000000000001:synthetic@192.0.2.2:443"),
        ]
        core = engine.Core()
        try:
            core.start(servers, {"portMixed": engine._free_loopback_port()})
            run_dir = Path(core._runtime.name)
            clients = list(core._external_procs)
            self.assertEqual(len(clients), 2)
            self.assertTrue(core.running())
            config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
            socks = [outbound for outbound in config["outbounds"] if outbound["type"] == "socks"]
            self.assertEqual([outbound.get("network") for outbound in socks], ["tcp", None])
        finally:
            core.stop()
        self.assertTrue(all(client.poll() is not None for client in clients))
        self.assertFalse(run_dir.exists())


class SessionIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt = QApplication.instance() or QApplication([])

    def test_passive_connect_uses_only_stateless_profiles(self):
        with (
            tempfile.TemporaryDirectory() as work,
            patch.object(engine, "state_dir", return_value=Path(work)),
            patch.object(engine, "core_version", return_value=None),
            patch.object(engine, "is_admin", return_value=False),
            patch.object(engine, "port_listening", return_value=False),
        ):
            backend = app.Backend()
            core = Mock()
            backend._core = core
            backend._poll_connect = Mock()
            direct = backend._make_server({"protocol": "vless", "address": "192.0.2.1", "port": 443})
            tailscale = backend._make_server(native_profiles.import_profiles(json.dumps({
                "type": "tailscale", "auth_key": "tskey-auth-synthetic", "exit_node": "100.64.0.10",
            }))[0])
            backend._cur()["servers"] = [direct, tailscale]
            backend._set_selected_server(direct)
            backend._mode = "proxy"
            backend._begin_connect()
            self.assertEqual(core.start.call_args.args[0], [direct])
            backend.disconnectVpn()
            backend._set_selected_server(tailscale)
            backend._begin_connect()
            self.assertEqual(core.start.call_args.args[0], [tailscale])
            backend.disconnectVpn()

    @unittest.skipUnless(Path(engine.core_cmd()[0]).is_file(), "Local sing-box required")
    def test_imported_ovpn_prompts_and_does_not_store_session_credentials(self):
        with (
            tempfile.TemporaryDirectory() as work,
            patch.object(engine, "state_dir", return_value=Path(work)),
            patch.object(engine, "core_version", return_value=None),
            patch.object(engine, "is_admin", return_value=False),
            patch.object(engine, "port_listening", return_value=False),
        ):
            profile_file = Path(work) / "example.ovpn"
            fingerprint = ":".join(["AB"] * 32)
            profile_file.write_text(
                f"client\ndev tun\nremote vpn.example.invalid 1194\npeer-fingerprint {fingerprint}\n"
                "auth-user-pass\nauth-nocache\n",
                encoding="utf-8",
            )
            backend = app.Backend()
            self.assertEqual(backend.importFromFile(str(profile_file)), 1)
            server = backend._cur()["servers"][0]
            backend._set_selected_server(server)
            backend._mode = "proxy"
            backend._core = Mock()
            backend._poll_connect = Mock()
            with patch.object(backend, "_request_openvpn_credentials", return_value=("alice", "ephemeral-secret")) as prompt:
                backend._begin_connect()
            prompt.assert_called_once()
            runtime_servers, settings = backend._core.start.call_args.args
            self.assertEqual(runtime_servers[0]["nativeOptions"]["password"], "ephemeral-secret")
            self.assertTrue(settings["_ephemeral_config"])
            self.assertNotIn("password", server["nativeOptions"])
            self.assertNotIn("password", backend._session_servers[0]["nativeOptions"])
            backend.disconnectVpn()

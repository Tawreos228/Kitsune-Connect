import base64
import http.client
import http.server
import json
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

import engine
from kitsune.modules import native_profiles, profiles, xray_bridge


_UUID = "00000000-0000-4000-8000-000000000001"
_ADDRESS = {"address": "192.0.2.1", "port": 443}
_TLS = {"tls": True, "sni": "example.invalid"}
_KEY = base64.b64encode(bytes(range(32))).decode()
_PEER = base64.urlsafe_b64encode(bytes(range(32, 64))).decode()
_VLESS = {"protocol": "vless", "uuid": _UUID}


class ProtocolCompatibilityTests(unittest.TestCase):
    def test_quic_share_links_use_native_tls(self):
        links = {
            "hysteria2": "hy2://synthetic@192.0.2.1:443?sni=example.invalid&insecure=1",
            "tuic": f"tuic://{_UUID}:synthetic@192.0.2.1:443?sni=example.invalid&allow_insecure=1&alpn=h3",
        }
        for protocol, link in links.items():
            with self.subTest(protocol=protocol):
                profile = profiles.parse_link(link)
                self.assertEqual(profile["protocol"], protocol)
                outbound = next(entry for entry in engine.gen_config(profile)["outbounds"]
                                if entry["tag"] == "proxy")
                self.assertEqual(outbound["tls"]["server_name"], "example.invalid")
                self.assertTrue(outbound["tls"]["insecure"])
                self.assertNotIn("utls", outbound["tls"])

        profile = profiles.parse_link(f"vless://{_UUID}@192.0.2.1:443?security=tls&fp=firefox")
        outbound = next(entry for entry in engine.gen_config(profile)["outbounds"]
                        if entry["tag"] == "proxy")
        self.assertEqual(outbound["tls"]["utls"], {"enabled": True, "fingerprint": "firefox"})

    @unittest.skipUnless(Path(engine.core_cmd()[0]).is_file(), "No local sing-box binary")
    def test_supported_profiles_pass_sing_box_check_in_both_modes(self):
        samples = {
            "VLESS": _VLESS,
            "VLESS Reality": {**_VLESS, **_TLS, "reality": True, "pbk": _PEER.rstrip("="),
                              "sid": "aabb", "flow": "xtls-rprx-vision"},
            "VLESS WS": {**_VLESS, **_TLS, "transport": "ws"},
            "VLESS gRPC": {**_VLESS, **_TLS, "transport": "grpc", "serviceName": "demo"},
            "VLESS HTTPUpgrade": {**_VLESS, **_TLS, "transport": "httpupgrade"},
            "VMess": {"protocol": "vmess", "uuid": _UUID, **_TLS},
            "Trojan": {"protocol": "trojan", "password": "synthetic", **_TLS},
            "Shadowsocks": {"protocol": "shadowsocks", "method": "chacha20-ietf-poly1305",
                            "password": "synthetic"},
            "Shadowsocks 2022": {"protocol": "shadowsocks", "method": "2022-blake3-aes-128-gcm",
                                 "password": base64.b64encode(bytes(range(16))).decode()},
            "Hysteria 2": {"protocol": "hysteria2", "password": "synthetic", **_TLS},
            "TUIC v5": {"protocol": "tuic", "uuid": _UUID, "password": "synthetic", **_TLS},
            "WireGuard": {"protocol": "wireguard", "wgKey": _KEY, "peerKey": _PEER,
                          "localAddr": "10.1.1.2/32"},
        }
        for name, profile in samples.items():
            for tun in (False, True):
                with self.subTest(protocol=name, tun=tun):
                    ok, message = engine.check_config(engine.gen_config({**_ADDRESS, **profile}, {"tun": tun}))
                    self.assertTrue(ok, message)

    def test_unsupported_vless_options_are_not_silently_discarded(self):
        for transport in ("xhttp", "splithttp", "quic"):
            profile = profiles.parse_link(f"vless://{_UUID}@192.0.2.1:443?type={transport}")
            self.assertEqual(profile["transport"], transport)
            with self.assertRaisesRegex(ValueError, "Unsupported sing-box transport"):
                engine.gen_config(profile)
        with self.assertRaisesRegex(ValueError, "VLESS encryption"):
            engine.gen_config({**_ADDRESS, **_VLESS, "encryption": "unsupported-test"})

    def test_awg_header_ranges_survive_import_and_rendering(self):
        profile = engine.parse_wireguard_conf(f"""
[Interface]
PrivateKey = {_KEY}
Address = 10.1.1.2/32
H1 = 100-200
H2 = 300

[Peer]
PublicKey = {_PEER}
Endpoint = 192.0.2.1:443
""")
        self.assertTrue(engine.is_awg_profile(profile))
        rendered = engine.gen_awg_conf(profile)
        self.assertIn("H1 = 100-200", rendered)
        self.assertIn("H2 = 300", rendered)

    @unittest.skipUnless(Path(engine.core_cmd()[0]).is_file(), "No local sing-box binary")
    def test_import_additional_share_links(self):
        links = {
            "anytls": "anytls://synthetic@192.0.2.1:443#AnyTLS",
            "http": "https://sample:synthetic@192.0.2.1:443#HTTPS",
            "socks": "socks5://sample:synthetic@192.0.2.1:1080#SOCKS",
            "naive": "naive+https://sample:synthetic@192.0.2.1:443#Naive",
        }
        for protocol, uri in links.items():
            with self.subTest(protocol=protocol):
                profile = profiles.parse_link(uri)
                self.assertEqual(profile["protocol"], protocol)
                self.assertEqual(profiles.parse_link(profiles.server_link(profile)), profile)
                if protocol == "naive" and not Path(engine.core_cmd()[0]).with_name("libcronet.dll").is_file():
                    continue
                ok, error = engine.validate_profile(profile)
                self.assertTrue(ok, error)

    @unittest.skipUnless(xray_bridge.XRAY_EXE.is_file(), "No local Xray binary")
    def test_xhttp_profile_is_validated_through_xray(self):
        profile = profiles.parse_link(f"vless://{_UUID}@192.0.2.1:443?security=tls&type=xhttp&path=%2Fa#Example")
        self.assertTrue(xray_bridge.requires_xray(profile))
        ok, error = engine.validate_profile(profile)
        self.assertTrue(ok, error)

    @unittest.skipUnless(Path(engine.core_cmd()[0]).is_file(), "No local sing-box binary")
    def test_native_json_resolves_and_namespaces_detours(self):
        tls = {"enabled": True, "server_name": "example.invalid"}
        leaf = {"type": "shadowtls", "tag": "cover", "server": "192.0.2.1", "server_port": 443,
                "version": 3, "password": "synthetic", "tls": tls}
        root = {"type": "shadowsocks", "tag": "proxy", "server": "192.0.2.1", "server_port": 443,
                "method": "aes-128-gcm", "password": "synthetic", "detour": "cover"}
        pair = native_profiles.import_profiles(json.dumps({"outbounds": [root, leaf]}))
        self.assertEqual(len(pair), 1)
        cfg = engine.gen_config(pair * 2, {"tun": True})
        members = {member["tag"]: member for member in cfg["outbounds"]}
        self.assertEqual(members["srv-0"]["detour"], "srv-0-chain-0")
        self.assertEqual(members["srv-1"]["detour"], "srv-1-chain-0")
        ok, error = engine.check_config(cfg)
        self.assertTrue(ok, error)

    def test_native_json_rejects_file_references_and_cycles(self):
        with self.assertRaisesRegex(ValueError, "self-contained"):
            native_profiles.import_profiles(json.dumps({"type": "ssh", "private_key_path": "secret.pem"}))
        with self.assertRaisesRegex(ValueError, "without loops"):
            native_profiles.import_profiles(json.dumps({"outbounds": [
                {"type": "socks", "tag": "a", "detour": "b"},
                {"type": "socks", "tag": "b", "detour": "a"},
            ]}))

    @unittest.skipUnless(Path(engine.core_cmd()[0]).is_file(), "No local sing-box binary")
    def test_native_openvpn_and_openconnect_validate_with_sing_box(self):
        samples = (
            {"type": "openvpn-client", "server": "192.0.2.1", "server_port": 1194, "mode": "tls",
             "username": "sample", "password": "synthetic", "tls": {"peer_fingerprint": ["00" * 32]}},
            {"type": "openconnect", "server": "https://vpn.example.invalid",
             "username": "sample", "password": "synthetic"},
        )
        for config in samples:
            profile = native_profiles.import_profiles(json.dumps(config))[0]
            for tun in (False, True):
                with self.subTest(protocol=config["type"], tun=tun):
                    ok, error = engine.check_config(engine.gen_config(profile, {"tun": tun}))
                    self.assertTrue(ok, error)

    @unittest.skipUnless(xray_bridge.XRAY_EXE.is_file() and Path(engine.core_cmd()[0]).is_file(),
                         "Local sing-box and Xray binaries are required")
    def test_xhttp_request_traverses_both_cores_and_stops_bridge(self):
        class Probe(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as work, http.server.HTTPServer(("127.0.0.1", 0), Probe) as target:
            threading.Thread(target=target.serve_forever, daemon=True).start()
            remote_port = engine._free_loopback_port()
            key = str(uuid.uuid4())
            config = Path(work) / "peer.json"
            config.write_text(json.dumps({
                "inbounds": [{"listen": "127.0.0.1", "port": remote_port, "protocol": "vless",
                              "settings": {"clients": [{"id": key}], "decryption": "none"},
                              "streamSettings": {"network": "xhttp", "xhttpSettings": {"path": "/test"}}}],
                "outbounds": [{"protocol": "freedom", "settings": {"finalRules": [
                    {"action": "allow", "network": "tcp", "ip": ["127.0.0.1/32"], "port": str(target.server_port)},
                ]}}],
            }), encoding="utf-8")
            peer = subprocess.Popen([str(xray_bridge.XRAY_EXE), "run", "-c", str(config)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            core = engine.Core()
            try:
                self.wait_for_listener(remote_port)
                mixed = engine._free_loopback_port()
                profile = profiles.parse_link(f"vless://{key}@127.0.0.1:{remote_port}?type=xhttp&path=%2Ftest")
                core.start(profile, {"portMixed": mixed, "rtLan": False, "rtRegionDirect": False})
                coordinator = core._xray_proc
                self.wait_for_listener(mixed)
                conn = http.client.HTTPConnection("127.0.0.1", mixed, timeout=4)
                try:
                    conn.request("GET", f"http://127.0.0.1:{target.server_port}/probe")
                    self.assertEqual(conn.getresponse().status, 204)
                finally:
                    conn.close()
                core.stop()
                self.assertIsNotNone(coordinator.poll())
            finally:
                core.stop()
                engine._stop_process(peer)
                target.shutdown()

    def wait_for_listener(self, port):
        end = time.monotonic() + 4
        while time.monotonic() < end:
            if engine.port_listening(port):
                return
            time.sleep(0.03)
        self.fail(f"Loopback listener did not start on port {port}")

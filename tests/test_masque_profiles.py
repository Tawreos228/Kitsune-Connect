import base64
import hashlib
import http.client
import http.server
import json
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

import engine
from kitsune.modules import masque_profiles, xray_bridge


def outbound(address="192.0.2.1", port=443, alpn="h3", *, pin=None):
    tls = {"alpn": [alpn]}
    if pin:
        tls.update(serverName="localhost", pinnedPeerCertSha256=pin)
    return {
        "protocol": "masque", "tag": "Local MASQUE",
        "settings": {"address": address, "port": port},
        "streamSettings": {
            "network": "masque",
            "security": "tls",
            "masqueSettings": {"user": "sample-user", "pass": "synthetic"},
            "tlsSettings": tls,
        },
    }


class MasqueProfileTests(unittest.TestCase):
    def test_import_only_extracts_masque_outbound(self):
        entry = outbound()
        entry["streamSettings"]["tlsSettings"]["alpn"] = "h3"
        entry["streamSettings"]["masqueSettings"]["xmux"] = {"maxConnections": 1}
        profiles = masque_profiles.parse_xray_json(json.dumps({
            "outbounds": [{"protocol": "freedom"}, entry],
            "inbounds": [{"protocol": "socks", "listen": "0.0.0.0"}],
        }))
        self.assertEqual(len(profiles), 1)
        profile = profiles[0]
        self.assertEqual(profile["protocol"], "masque")
        self.assertTrue(xray_bridge.requires_xray(profile))
        built = masque_profiles.build_outbound(profile, "out-1")
        self.assertEqual(built["streamSettings"]["masqueSettings"]["user"], "sample-user")
        self.assertEqual(built["streamSettings"]["masqueSettings"]["xmux"], {"maxConnections": 1})
        self.assertEqual(masque_profiles.server_link(profile), "")
        self.assertEqual(built["tag"], "out-1")
        self.assertIsNone(masque_profiles.parse_xray_json('{"outbounds":[{"type":"direct"}]}'))

    def test_rejects_file_references_and_disabled_verification(self):
        for tls in ({"allowInsecure": True}, {"certificates": [{"certificateFile": "pem.txt"}]},
                    {"masterKeyLog": "log.txt"}, {"alpn": ["http/1.1"]}):
            with self.subTest(tls=tls):
                entry = outbound()
                entry["streamSettings"]["tlsSettings"] = tls
                with self.assertRaises(ValueError):
                    masque_profiles.parse_xray_json(json.dumps(entry))

    def test_share_link_can_preserve_basic_auth_and_path(self):
        entry = outbound(alpn="h2")
        entry["streamSettings"]["masqueSettings"]["path"] = "/client/connect"
        profile = masque_profiles.import_outbounds(entry)[0]
        restored = masque_profiles.parse_link(masque_profiles.server_link(profile))
        self.assertEqual(restored["masqueTLS"]["alpn"], ["h2"])
        self.assertEqual(restored["masqueSettings"]["path"], "/client/connect")
        expected = "Basic " + base64.b64encode(b"sample-user:synthetic").decode("ascii")
        self.assertEqual(restored["masqueSettings"]["headers"], {"Authorization": expected})

    def test_v2rayng_warp_share_link_round_trip(self):
        query = urlencode({
            "type": "masque", "security": "tls", "alpn": "h3", "publickey": "public-value",
            "address": "10.1.0.2/32,fd00::2/128", "dns": "1.1.1.1,2606:4700:4700::1111",
        })
        uri = f"masque://private%2Bvalue@[2001:db8::1]:443?{query}#WARP"
        profile = masque_profiles.parse_link(uri)
        self.assertEqual(profile["masqueSettings"]["warp"], {
            "privateKey": "private+value", "publicKey": "public-value",
            "address": ["10.1.0.2/32", "fd00::2/128"],
        })
        self.assertEqual(masque_profiles.parse_link(masque_profiles.server_link(profile)), profile)

    @unittest.skipUnless(xray_bridge.XRAY_EXE.is_file() and Path(engine.core_cmd()[0]).is_file(),
                         "Local sing-box and Xray binaries are required")
    def test_http_request_via_local_masque_peer_over_h2_and_h3(self):
        class Probe(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as work, http.server.HTTPServer(("127.0.0.1", 0), Probe) as target:
            threading.Thread(target=target.serve_forever, daemon=True).start()
            remote_port = engine._free_loopback_port()
            synthetic_address = "198.51.100.10"
            cert = json.loads(subprocess.check_output(
                [str(xray_bridge.XRAY_EXE), "tls", "cert", "--domain=localhost", "--json"], text=True, timeout=10,
            ))
            pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert("\n".join(cert["certificate"]))).hexdigest()
            config = Path(work) / "peer.json"
            config.write_text(json.dumps({
                "inbounds": [
                    {
                        "listen": "127.0.0.1", "port": remote_port, "protocol": "masque",
                        "settings": {"users": [{"email": "sample-user", "pass": "synthetic"}],
                                     "address": ["10.64.0.1/24"]},
                        "streamSettings": {"network": "masque", "security": "tls",
                                           "tlsSettings": {"alpn": ["h2", "h3"], "certificates": [cert]}},
                    },
                ],
                # The userspace stack routes reserved test IPs through the tunnel.
                # Redirect only this fixture's target to a localhost HTTP server.
                "outbounds": [{"protocol": "freedom", "settings": {
                    "redirect": f"127.0.0.1:{target.server_port}",
                    "finalRules": [{"action": "allow", "network": "tcp", "port": str(target.server_port),
                                    "ip": [f"{synthetic_address}/32", "127.0.0.1/32"]}],
                }}],
            }), encoding="utf-8")
            peer = subprocess.Popen([str(xray_bridge.XRAY_EXE), "run", "-c", str(config)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            core = engine.Core()
            try:
                self.wait_for_listener(remote_port)
                for alpn in ("h2", "h3"):
                    with self.subTest(alpn=alpn):
                        profile = masque_profiles.import_outbounds(outbound("127.0.0.1", remote_port, alpn, pin=pin))[0]
                        ok, error = engine.validate_profile(profile)
                        self.assertTrue(ok, error)
                        mixed = engine._free_loopback_port()
                        core.start(profile, {"portMixed": mixed, "rtLan": False, "rtRegionDirect": False})
                        self.wait_for_listener(mixed)
                        conn = http.client.HTTPConnection("127.0.0.1", mixed, timeout=6)
                        try:
                            conn.request("GET", f"http://{synthetic_address}:{target.server_port}/probe")
                            self.assertEqual(conn.getresponse().status, 204)
                        finally:
                            conn.close()
            finally:
                core.stop()
                engine._stop_process(peer)
                target.shutdown()

    def wait_for_listener(self, port):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if engine.port_listening(port):
                return
            time.sleep(0.03)
        self.fail(f"Listener did not start on port {port}")

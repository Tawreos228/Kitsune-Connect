import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from kitsune.modules import external_clients


_MIERU_PROFILE = (
    "mierus://alice:s%3Aecret@vpn.example?profile=home&port=6666&port=7000-7005&"
    "protocol=TCP&protocol=UDP&handshake-mode=HANDSHAKE_NO_WAIT&"
    "traffic-pattern=CCoQARoECAEQCiIYCAMQASoIMDAwMTAyMDMqCDA0MDUwNjA3"
)
_MIERU_STANDARD = (
    "mieru://CpsBCgdkZWZhdWx0ElgKBWJhb3ppEg1tYW5saWFucGVuZmVuGkA0MGFiYWM0MGY1OWRhNTVkYWQ2YTk5"
    "ODMxYTUxMTY1MjJmYmM4MGUzODViYjFhYjE0ZGM1MmRiMzY4ZjczOGE0Gi8SCWxvY2FsaG9zdBoFCIo0EAIa"
    "DRACGgk5OTk5LTk5OTkaBQjZMhABGgUIoCYQASD4CioCCAQSB2RlZmF1bHQYnUYguAgwBTgA"
)
_JUICITY_PIN = base64.b64encode(bytes(range(32))).decode("ascii")
_JUICITY_PROFILE = (
    "juicity://00000000-0000-4000-8000-000000000001:s%40cret@[2001:db8::1]:443?"
    + urlencode({"pinned_certchain_sha256": _JUICITY_PIN, "sni": "vpn.example", "congestion_control": "cubic"})
    + "#Juicity"
)


class ExternalClientTests(unittest.TestCase):
    def test_mieru_simple_link_round_trip_preserves_bindings_and_traffic_pattern(self):
        profile = external_clients.parse_link(_MIERU_PROFILE)
        options = profile["externalOptions"]
        self.assertEqual(profile["password"], "s:ecret")
        self.assertEqual(options["servers"][0], {
            "domainName": "vpn.example", "portBindings": [
                {"port": 6666, "protocol": "TCP"}, {"portRange": "7000-7005", "protocol": "UDP"},
            ],
        })
        self.assertEqual(options["handshake"], "HANDSHAKE_NO_WAIT")
        self.assertEqual(external_clients.parse_link(external_clients.share_link(profile)), profile)

    def test_mieru_standard_link_round_trip_preserves_failover_and_hashed_credentials(self):
        profile = external_clients.parse_link(_MIERU_STANDARD)
        self.assertEqual(profile["port"], 6666)
        options = profile["externalOptions"]
        profile["password"] = ""
        options["servers"].append({
            "ipAddress": "2001:db8::1", "portBindings": [{"port": 443, "protocol": "UDP"}],
        })
        # A standard link carries the protobuf dialer and must stay a standard link on export.
        options["dialer"] = "CAESBTEuMi4zGOgH"
        shared = external_clients.share_link(profile)
        self.assertTrue(shared.startswith("mieru://"))
        self.assertEqual(external_clients.parse_link(shared), profile)

    def test_invalid_links_are_rejected(self):
        for uri in (
            "mieru://No!",
            "mierus://alice:pwd@vpn.example?port=10-1&protocol=TCP",
            "mierus://alice:pwd@vpn.example?port=80&port=443&protocol=TCP",
            "juicity://bad-uuid:secret@vpn.example",
        ):
            with self.subTest(uri=uri):
                self.assertIsNone(external_clients.parse_link(uri))

    def test_juicity_round_trip_preserves_tls_pin_and_ipv6_server(self):
        profile = external_clients.parse_link(_JUICITY_PROFILE)
        self.assertEqual(profile["address"], "2001:db8::1")
        self.assertEqual(profile["sni"], "vpn.example")
        self.assertEqual(profile["externalOptions"], {"pin": _JUICITY_PIN, "congestion": "cubic"})
        self.assertFalse(profile["insecure"])
        self.assertEqual(external_clients.parse_link(external_clients.share_link(profile)), profile)

    def test_juicity_normalizes_hex_and_urlsafe_tls_pins(self):
        digest = bytes([255]) * 32
        expected = base64.b64encode(digest).decode("ascii")
        for pin in (digest.hex(), base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")):
            with self.subTest(pin=pin):
                query = urlencode({"pinned_certchain_sha256": pin})
                uri = _JUICITY_PROFILE.split("?", 1)[0] + "?" + query
                profile = external_clients.parse_link(uri)
                self.assertEqual(profile["externalOptions"]["pin"], expected)

    def test_mixed_group_uses_separate_authenticated_loopback_ports(self):
        native = {"protocol": "trojan"}
        mieru = external_clients.parse_link(_MIERU_PROFILE)
        juicity = external_clients.parse_link(_JUICITY_PROFILE)
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            for filename in ("mieru.exe", "juicity-client.exe"):
                (directory / filename).touch()
            ports = iter([39100, 39101])
            with patch.object(external_clients, "CORE_DIR", directory):
                transformed, plans = external_clients.prepare_profiles(
                    [mieru, native, juicity], directory, ports.__next__,
                )
            self.assertIs(transformed[1], native)
            self.assertNotEqual(plans[0].password, plans[1].password)
            self.assertEqual([plan.port for plan in plans], [39100, 39101])
            for plan, index in zip(plans, (0, 2)):
                self.assertEqual(plan.command[:2], [str(plan.executable), "run"])
                outbound = {
                    "protocol": "socks", "address": "127.0.0.1", "port": plan.port,
                    "username": plan.username, "password": plan.password,
                }
                if plan.protocol == "mieru":
                    outbound["socksNetwork"] = "tcp"
                self.assertEqual(transformed[index], outbound)
            proto_path = Path(plans[0].env["MIERU_CONFIG_FILE"])
            local = external_clients._protobuf(proto_path.read_bytes())
            self.assertEqual(local[3], [0])
            self.assertEqual(local[7], [0])
            self.assertEqual(local[10], [
                external_clients._wire(1, plans[0].username) + external_clients._wire(2, plans[0].password),
            ])
            juicity_config = json.loads(Path(plans[1].command[-1]).read_text(encoding="utf-8"))
            self.assertEqual(juicity_config["server"], "[2001:db8::1]:443")
            self.assertEqual(juicity_config["pinned_certchain_sha256"], _JUICITY_PIN)
            self.assertTrue(juicity_config["listen"].endswith("@127.0.0.1:39101"))


if __name__ == "__main__":
    unittest.main()

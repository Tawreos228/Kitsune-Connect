import unittest
from pathlib import Path

import engine
from kitsune.modules import profiles
from kitsune.modules.openvpn_profiles import parse_ovpn


_PIN = ":".join(("AB",) * 32)
_BASE = f"client\ndev tun\nremote vpn.example.invalid 1194\npeer-fingerprint {_PIN}\n"
_STATIC = ("-----BEGIN OpenVPN Static key V1-----\n"
           + "\n".join(("12" * 16,) * 16)
           + "\n-----END OpenVPN Static key V1-----")


class OpenVPNImportTests(unittest.TestCase):
    def test_multi_remote_and_transport(self):
        profile = parse_ovpn(
            _BASE + "proto tcp4-client\nremote [2001:db8::1] 443 udp6\nremote-random\n",
            name="Office test",
        )
        self.assertEqual(profile["name"], "Office test")
        self.assertEqual(profile["address"], "vpn.example.invalid")
        endpoint = profile["nativeOptions"]
        self.assertTrue(endpoint["remote_random"])
        self.assertEqual(endpoint["servers"], [
            {"server": "vpn.example.invalid", "server_port": 1194, "network": "tcp4"},
            {"server": "2001:db8::1", "server_port": 443, "network": "udp6"},
        ])
        self.assertEqual(endpoint["tls"]["peer_fingerprint"], ["ab" * 32])

    def test_pem_blocks_are_preserved(self):
        text = """
client
remote vpn.example.invalid
verify-x509-name "VPN Endpoint" name
<ca>
-----BEGIN CERTIFICATE-----
Q0E=
-----END CERTIFICATE-----
</ca>
cert [inline]
<cert>
-----BEGIN CERTIFICATE-----
Q0xJRU5U
-----END CERTIFICATE-----
</cert>
<key>
-----BEGIN PRIVATE KEY-----
S0VZ
-----END PRIVATE KEY-----
</key>
"""
        tls = parse_ovpn(text)["nativeOptions"]["tls"]
        self.assertIn("-----BEGIN CERTIFICATE-----\nQ0E=", tls["certificate"])
        self.assertIn("-----BEGIN CERTIFICATE-----\nQ0xJRU5U", tls["client_certificate"])
        self.assertIn("-----BEGIN PRIVATE KEY-----\nS0VZ", tls["client_key"])
        self.assertEqual(tls["server_name"], "VPN Endpoint")
        self.assertEqual(tls["server_name_type"], "name")

    def test_password_prompt_and_nocache(self):
        pending = parse_ovpn(_BASE + "auth-user-pass\n")
        self.assertTrue(pending["openvpnAskCredentials"])
        self.assertNotIn("password", pending["nativeOptions"])
        authenticated = parse_ovpn(_BASE + "auth-user-pass\n", username="tester", password="synthetic")
        self.assertFalse(authenticated["openvpnAskCredentials"])
        self.assertEqual(authenticated["nativeOptions"]["password"], "synthetic")
        block = "auth-user-pass [inline]\n<auth-user-pass>\ntester\nsynthetic#word\n</auth-user-pass>\n"
        inline = parse_ovpn(_BASE + block)
        self.assertEqual(inline["nativeOptions"]["password"], "synthetic#word")
        no_cache = parse_ovpn(_BASE + block + "auth-nocache\n")
        self.assertTrue(no_cache["openvpnAskCredentials"])
        self.assertNotIn("username", no_cache["nativeOptions"])
        self.assertNotIn("password", no_cache["nativeOptions"])

    def test_rejects_file_references_and_scripts(self):
        for directive in ("ca ./ca.pem", "cert C:\\secret.pem", "auth-user-pass password.txt",
                          "plugin x", "up x", "pkcs12 file.p12", "crl-verify revocations.pem"):
            with self.subTest(directive=directive), self.assertRaises(ValueError):
                parse_ovpn(_BASE + directive + "\n")

    def test_rejects_missing_trust_credentials_and_malformed_settings(self):
        base_without_trust = "client\nremote vpn.example.invalid\n"
        for text in (base_without_trust, _BASE + "peer-fingerprint\n",
                     _BASE + "peer-fingerprint bad\n", _BASE + "dev tap\n",
                     _BASE + "port 65536\n", _BASE + "remote x 1194 tcp-server\n",
                     _BASE + "<cert>\nnot-closed\n",
                     _BASE + "<cert>\ncert only\n</cert>\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_ovpn(text)

    def test_preserves_control_tls_negotiation_and_routing(self):
        endpoint = parse_ovpn(
            _BASE + "key-direction 1\nauth SHA256\ndata-ciphers AES-256-GCM:CHACHA20-POLY1305\n"
            "cipher AES-256-CBC\nroute-nopull\npull-filter ignore \"redirect-gateway\"\n"
            "route 10.11.0.0 255.255.0.0 vpn_gateway\nmssfix 0\n"
            + f"<tls-auth>\n{_STATIC}\n</tls-auth>\n",
        )["nativeOptions"]
        self.assertEqual(endpoint["tls"]["control_wrap"], {"type": "tls_auth", "direction": "client", "key": _STATIC})
        self.assertEqual(endpoint["data_ciphers"], ["AES-256-GCM", "CHACHA20-POLY1305"])
        self.assertEqual(endpoint["data_ciphers_fallback"], "AES-256-CBC")
        self.assertTrue(endpoint["route_no_pull"])
        self.assertEqual(endpoint["routes"], ["10.11.0.0/16"])
        self.assertEqual(endpoint["pull_filters"], [{"action": "ignore", "text": "redirect-gateway"}])
        self.assertTrue(endpoint["mss_fix_disabled"])

    @unittest.skipUnless(Path(engine.core_cmd()[0]).is_file(), "Local sing-box binary is required")
    def test_converted_profile_passes_sing_box_check(self):
        profile = profiles.make_server(parse_ovpn(
            _BASE + "remote [2001:db8::1] 443 tcp6-client\nremote-cert-tls server\n"
            "auth-user-pass\nkeepalive 10 60\nmssfix 1300 mtu\n"
            f"<tls-crypt>\n{_STATIC}\n</tls-crypt>\n",
            username="tester", password="synthetic",
        ))
        for tun in (False, True):
            with self.subTest(tun=tun):
                ok, error = engine.check_config(engine.gen_config(profile, {"tun": tun}))
                self.assertTrue(ok, error)

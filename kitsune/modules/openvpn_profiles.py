"""Convert self-contained OpenVPN client files to sing-box endpoint profiles."""

import ipaddress
import re
import shlex
from collections import defaultdict

from .native_profiles import MAX_PROFILE_FILE


_INLINE = {"ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2", "auth-user-pass", "peer-fingerprint"}
_REPEATABLE = {"remote", "pull-filter", "peer-fingerprint", "route", "route-ipv6"}
_FLAGS = {
    "client", "pull", "tls-client", "nobind", "persist-key", "persist-tun", "remote-random",
    "route-nopull", "block-ipv6", "auth-nocache",
}
# OpenVPN's logging, command permissions and retry timers are owned by the application.
_IGNORED_LOCAL = {"verb", "mute", "resolv-retry", "script-security", "connect-retry", "connect-retry-max"}
_TLS_FIELDS = {
    "tls-cipher": "cipher", "tls-groups": "groups", "tls-version-min": "version_min",
    "tls-version-max": "version_max", "remote-cert-tls": "remote_certificate_tls",
    "remote-cert-eku": "remote_certificate_eku", "remote-cert-ku": "remote_certificate_ku",
    "tls-cert-profile": "certificate_profile", "ns-cert-type": "ns_certificate_type",
}
_DATA_FIELDS = {
    "auth": "auth", "topology": "topology", "data-ciphers-fallback": "data_ciphers_fallback",
    "allow-compression": "allow_compression", "comp-lzo": "compression_lzo", "compress": "compression",
    "auth-retry": "auth_retry",
}
_SECONDS = {
    "ping": "ping_interval", "ping-restart": "ping_restart", "reneg-sec": "renegotiate_interval",
    "tls-timeout": "tls_timeout", "hand-window": "handshake_window",
}
_UINTS = {"tun-mtu": "mtu", "fragment": "fragment", "reneg-bytes": "renegotiate_bytes",
          "reneg-pkts": "renegotiate_packets"}
_SUPPORTED = _INLINE | _REPEATABLE | _FLAGS | _IGNORED_LOCAL | _TLS_FIELDS.keys() | _DATA_FIELDS.keys() | (
    _SECONDS.keys() | _UINTS.keys() | {
        "dev", "dev-type", "proto", "port", "rport", "cipher", "data-ciphers", "ncp-ciphers",
        "key-direction", "verify-x509-name", "redirect-gateway", "redirect-private", "mssfix",
        "explicit-exit-notify", "keepalive", "replay-window",
    }
)


def _read_options(text: str) -> tuple[dict, dict]:
    options = defaultdict(list)
    inline = {}
    section = None
    content = []
    for line in text.lstrip("\ufeff").splitlines():
        trimmed = line.strip()
        if section:
            if trimmed.lower() == f"</{section}>":
                if not any(row.strip() for row in content):
                    raise ValueError(f"OpenVPN <{section}> block is empty")
                inline[section] = content
                section = None
            else:
                content.append(line)
            continue
        if not trimmed or trimmed.startswith(("#", ";")):
            continue
        if trimmed.startswith("<"):
            match = re.fullmatch(r"<([a-z0-9-]+)>", trimmed, re.IGNORECASE)
            if not match or match[1].lower() not in _INLINE:
                raise ValueError("Unsupported OpenVPN inline block")
            section = match[1].lower()
            if section in inline:
                raise ValueError(f"Duplicate OpenVPN <{section}> block")
            content = []
            continue
        lexer = shlex.shlex(trimmed, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = "#;"
        try:
            directive, *args = list(lexer)
        except ValueError as exc:
            raise ValueError("Malformed OpenVPN directive") from exc
        directive = directive.removeprefix("--").lower()
        if directive not in _SUPPORTED:
            label = directive if re.fullmatch(r"[a-z0-9-]+", directive) else "unknown"
            raise ValueError(f"Unsupported OpenVPN directive: {label}")
        if directive in options and directive not in _REPEATABLE:
            raise ValueError(f"Duplicate OpenVPN directive: {directive}")
        options[directive].append(args)
    if section:
        raise ValueError(f"Unclosed OpenVPN <{section}> block")
    return options, inline


def _args(options: dict, key: str, minimum: int, maximum: int) -> list:
    if key not in options:
        return []
    values = options[key][0]
    if not minimum <= len(values) <= maximum:
        raise ValueError(f"Invalid arguments for OpenVPN {key}")
    return values


def _integer(value: str, key: str, minimum: int = 0, maximum: int = 4294967295) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > len(str(maximum)):
        raise ValueError(f"Invalid number for OpenVPN {key}")
    result = int(value)
    if not minimum <= result <= maximum:
        raise ValueError(f"Invalid number for OpenVPN {key}")
    return result


def _transport(value: str) -> str:
    proto = value.lower().removesuffix("-client")
    if proto not in ("udp", "udp4", "udp6", "tcp", "tcp4", "tcp6"):
        raise ValueError("Unsupported OpenVPN transport")
    return proto


def _remotes(options: dict) -> list[dict]:
    remote_port = _args(options, "rport", 1, 1)
    common_port = _args(options, "port", 1, 1)
    port = remote_port or common_port
    default_port = _integer(port[0], "port", 1, 65535) if port else 1194
    vals = _args(options, "proto", 1, 1)
    network = _transport(vals[0]) if vals else "udp"
    servers = []
    for remote in options.get("remote", []):
        if not 1 <= len(remote) <= 3:
            raise ValueError("Invalid OpenVPN remote")
        host = remote[0]
        if host.startswith("[") and host.endswith("]"):
            host = host[1:-1]
        try:
            ipaddress.ip_address(host)
        except ValueError:
            labels = host.removesuffix(".").split(".")
            if len(host) > 254 or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label, re.IGNORECASE | re.ASCII)
                for label in labels
            ):
                raise ValueError("Invalid OpenVPN remote hostname") from None
        port = _integer(remote[1], "remote port", 1, 65535) if len(remote) >= 2 else default_port
        proto = _transport(remote[2]) if len(remote) == 3 else network
        servers.append({"server": host, "server_port": port, "network": proto})
    if not servers:
        raise ValueError("OpenVPN profile has no remote server")
    return servers


def _inline_only(options: dict, inline: dict, key: str) -> str:
    args = _args(options, key, 0, 1)
    if key in options and (key not in inline or (args and args != ["[inline]"])):
        raise ValueError(f"OpenVPN {key} must be embedded in the imported file")
    return "\n".join(inline[key]) if key in inline else ""


def _control_wrap(options: dict, inline: dict) -> dict | None:
    modes = [key for key in ("tls-auth", "tls-crypt", "tls-crypt-v2") if key in options or key in inline]
    direction = _args(options, "key-direction", 1, 1)
    if len(modes) > 1 or (direction and modes != ["tls-auth"]):
        raise ValueError("Conflicting OpenVPN control channel options")
    if not modes:
        return None
    mode = modes[0]
    args = _args(options, mode, 0, 2 if mode == "tls-auth" else 1)
    if mode not in inline or (args and args[0] != "[inline]"):
        raise ValueError(f"OpenVPN {mode} must be embedded in the imported file")
    if len(args) == 2:
        if direction and direction != [args[1]]:
            raise ValueError("Conflicting OpenVPN key-direction options")
        direction = [args[1]]
    wrap = {"type": mode.replace("-", "_"), "key": "\n".join(inline[mode])}
    if direction:
        if direction[0] not in ("0", "1"):
            raise ValueError("Invalid OpenVPN key-direction")
        wrap["direction"] = "server" if direction[0] == "0" else "client"
    return wrap


def _tls_options(options: dict, inline: dict) -> dict:
    tls = {}
    for directive, key in (("ca", "certificate"), ("cert", "client_certificate"), ("key", "client_key")):
        content = _inline_only(options, inline, directive)
        if content:
            tls[key] = content
    if bool(tls.get("client_certificate")) != bool(tls.get("client_key")):
        raise ValueError("OpenVPN client certificate and private key must both be embedded")

    fingerprints = []
    for row in options.get("peer-fingerprint", []):
        if len(row) != 1:
            raise ValueError("Invalid arguments for OpenVPN peer-fingerprint")
        if row[0] == "[inline]":
            if "peer-fingerprint" not in inline:
                raise ValueError("Missing OpenVPN peer-fingerprint block")
        else:
            fingerprints.append(row[0])
    fingerprints.extend(line.strip() for line in inline.get("peer-fingerprint", []) if line.strip())
    fingerprints = [fp.replace(":", "").lower() for fp in fingerprints]
    if any(not re.fullmatch(r"[a-f0-9]{64}", fp) for fp in fingerprints):
        raise ValueError("Invalid OpenVPN SHA-256 peer fingerprint")
    if fingerprints:
        tls["peer_fingerprint"] = fingerprints
    if not tls.get("certificate") and not fingerprints:
        raise ValueError("OpenVPN requires an inline CA certificate or SHA-256 peer fingerprint")

    for directive, key in _TLS_FIELDS.items():
        values = _args(options, directive, 1, 24 if directive == "remote-cert-ku" else 1)
        if values:
            tls[key] = values if directive == "remote-cert-ku" else values[0]
    name = _args(options, "verify-x509-name", 1, 2)
    if name:
        kind = name[1] if len(name) == 2 else "subject"
        if kind not in ("subject", "name", "name-prefix"):
            raise ValueError("Invalid OpenVPN verify-x509-name type")
        tls.update(server_name=name[0], server_name_type=kind)
    wrap = _control_wrap(options, inline)
    if wrap:
        tls["control_wrap"] = wrap
    return tls


def _tunnel_options(options: dict) -> dict:
    result = {}
    for directive, key in _DATA_FIELDS.items():
        value = _args(options, directive, 0 if directive == "comp-lzo" else 1, 1)
        if directive in options:
            result[key] = value[0] if value else "adaptive"
    for directive, key in _UINTS.items():
        value = _args(options, directive, 1, 1)
        if value:
            result[key] = _integer(value[0], directive)
    for directive, key in _SECONDS.items():
        value = _args(options, directive, 1, 1)
        if value:
            seconds = _integer(value[0], directive)
            if not seconds and directive in ("ping-restart", "reneg-sec"):
                result[{"ping-restart": "ping_restart_disabled", "reneg-sec": "renegotiate_disabled"}[directive]] = True
            else:
                result[key] = f"{seconds}s"
    keepalive = _args(options, "keepalive", 2, 2)
    if keepalive:
        if "ping" in options or "ping-restart" in options:
            raise ValueError("Conflicting OpenVPN keepalive and ping options")
        result.update(ping_interval=f"{_integer(keepalive[0], 'keepalive', 1)}s",
                      ping_restart=f"{_integer(keepalive[1], 'keepalive', 1)}s")
    replay = _args(options, "replay-window", 1, 2)
    if replay:
        result["replay_window"] = _integer(replay[0], "replay-window", 1, 65536)
        if len(replay) == 2:
            result["replay_window_time"] = f"{_integer(replay[1], 'replay-window', 1, 600)}s"
    current_ciphers = _args(options, "data-ciphers", 1, 1)
    legacy_ciphers = _args(options, "ncp-ciphers", 1, 1)
    data_ciphers = current_ciphers or legacy_ciphers
    if data_ciphers:
        result["data_ciphers"] = data_ciphers[0].split(":")
    cipher = _args(options, "cipher", 1, 1)
    if cipher:
        result.setdefault("data_ciphers_fallback", cipher[0])
    mss = _args(options, "mssfix", 0, 2)
    if mss:
        size = _integer(mss[0], "mssfix")
        if not size:
            result["mss_fix_disabled"] = True
        else:
            result["mss_fix"] = size
        if len(mss) == 2:
            if not size or mss[1] not in ("mtu", "fixed"):
                raise ValueError("Invalid OpenVPN mssfix mode")
            result["mss_fix_mode"] = mss[1]
    explicit = _args(options, "explicit-exit-notify", 0, 1)
    if "explicit-exit-notify" in options:
        result["explicit_exit_notify"] = _integer(explicit[0], "explicit-exit-notify") if explicit else 1
    return result


def _routing_options(options: dict) -> dict:
    result = {}
    for directive in ("route-nopull", "block-ipv6"):
        if directive in options:
            result[{"route-nopull": "route_no_pull", "block-ipv6": "block_ipv6"}[directive]] = True
    for directive in ("redirect-gateway", "redirect-private"):
        if directive in options:
            if "redirect_gateway_flags" in result:
                raise ValueError("Conflicting OpenVPN redirect options")
            flags = _args(options, directive, 0, 6)
            allowed = {"def1", "ipv6", "!ipv4", "local", "autolocal", "bypass-dhcp", "bypass-dns"}
            if not set(flags) <= allowed:
                raise ValueError(f"Unsupported OpenVPN {directive} flag")
            result[directive.replace("-", "_")] = True
            result["redirect_gateway_flags"] = flags
    filters = options.get("pull-filter", [])
    if filters:
        if any(len(row) != 2 or row[0] not in ("accept", "ignore", "reject") or not row[1] for row in filters):
            raise ValueError("Invalid OpenVPN pull-filter")
        result["pull_filters"] = [{"action": row[0], "text": row[1]} for row in filters]
    routes = []
    for directive, version in (("route", 4), ("route-ipv6", 6)):
        for row in options.get(directive, []):
            if not 1 <= len(row) <= (3 if version == 4 else 2):
                raise ValueError(f"Invalid OpenVPN {directive}")
            prefix = row[0]
            if version == 4 and len(row) >= 2:
                prefix += "/" + row[1]
            tails = row[2:] if version == 4 else row[1:]
            if tails and tails != ["vpn_gateway"]:
                raise ValueError(f"Unsupported gateway in OpenVPN {directive}")
            try:
                network = ipaddress.ip_network(prefix, strict=False)
            except ValueError:
                raise ValueError(f"Invalid OpenVPN {directive} prefix") from None
            if network.version != version:
                raise ValueError(f"Invalid OpenVPN {directive} address family")
            routes.append(str(network))
    if routes:
        result["routes"] = routes
    return result


def parse_ovpn(text: str, *, name: str = "", username: str = "", password: str = "") -> dict:
    """Translate a profile without reading file references or executing directives."""
    if len(text) > MAX_PROFILE_FILE or "\x00" in text:
        raise ValueError("Invalid or oversized OpenVPN profile")
    options, inline = _read_options(text)
    for key in _FLAGS:
        _args(options, key, 0, 0)
    for key in _IGNORED_LOCAL:
        _args(options, key, 1, 2 if key == "connect-retry" else 1)
    for key in ("dev", "dev-type"):
        args = _args(options, key, 1, 1)
        if args and not re.fullmatch(r"tun[0-9]*" if key == "dev" else r"tun", args[0]):
            raise ValueError("OpenVPN TAP or custom network devices are unsupported")
    servers = _remotes(options)
    endpoint = {"type": "openvpn-client", "mode": "tls", "tls": _tls_options(options, inline),
                **_tunnel_options(options), **_routing_options(options)}
    if len(servers) == 1:
        endpoint.update(servers[0])
    else:
        endpoint.update(servers=servers, remote_random="remote-random" in options)

    auth = _args(options, "auth-user-pass", 0, 1)
    if auth and (auth != ["[inline]"] or "auth-user-pass" not in inline):
        raise ValueError("OpenVPN auth-user-pass file references are unsupported. Use a bare auth-user-pass directive or an inline block.")
    ask_credentials = False
    if "auth-user-pass" in options or "auth-user-pass" in inline:
        if "auth-user-pass" in inline:
            credentials = inline["auth-user-pass"]
            if len(credentials) != 2 or not all(credentials):
                raise ValueError("OpenVPN auth-user-pass block must contain a username and password")
            username, password = credentials
        ask_credentials = "auth-nocache" in options or not (username and password)
        if not ask_credentials:
            endpoint.update(username=username, password=password)
    elif username or password:
        raise ValueError("This OpenVPN profile does not request a username and password")

    first = servers[0]
    return {"protocol": "openvpn-client", "name": name or first["server"],
            "address": first["server"], "port": first["server_port"],
            "nativeSection": "endpoints", "nativeOptions": endpoint, "nativeChain": [],
            "openvpnAskCredentials": ask_credentials}

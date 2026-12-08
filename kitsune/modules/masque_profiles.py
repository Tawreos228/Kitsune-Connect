"""Import MASQUE CONNECT-IP profiles with Xray's client-side schema."""

import base64
import ipaddress
import json
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit


_TLS_KEYS = frozenset({
    "serverName", "alpn", "fingerprint", "verifyPeerCertByName", "pinnedPeerCertSha256",
    "useSystemCA", "disableSystemRoot", "enableSessionResumption", "allowInsecure",
    "minVersion", "maxVersion", "certificates", "cipherSuites", "curvePreferences", "rejectUnknownSni",
})
_TLS_LINK_FIELDS = {
    "sni": "serverName", "fp": "fingerprint", "vcn": "verifyPeerCertByName", "pcs": "pinnedPeerCertSha256",
}


def _object(value, label: str, keys: set | frozenset) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"MASQUE {label} must be an object")
    unsupported = value.keys() - keys
    if unsupported:
        raise ValueError(f"Unsupported MASQUE {label} field: {min(unsupported)}")
    return value


def _require_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\x00"):
        raise ValueError(f"Invalid MASQUE {label}")
    return value


def _string_list(value, label: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"Invalid MASQUE {label}")
    return [_require_text(item, label) for item in value]


def _validate_tls(tls: dict) -> None:
    _object(tls, "TLS", _TLS_KEYS)
    if tls.get("allowInsecure"):
        raise ValueError("MASQUE requires TLS certificate verification")
    if "alpn" in tls and any(alpn not in ("h2", "h3") for alpn in _tls_alpn(tls)):
        raise ValueError("MASQUE ALPN must use h2 or h3")
    if "certificates" in tls:
        certs = tls["certificates"]
        if not isinstance(certs, list):
            raise ValueError("MASQUE certificates must be a list")
        for cert in certs:
            _object(cert, "certificate", {"certificate", "key", "usage"})
            for name in ("certificate", "key"):
                if name == "key" and name not in cert:
                    continue
                data = cert.get(name)
                if not isinstance(data, list) or not data or any(not isinstance(line, str) or "\x00" in line for line in data):
                    raise ValueError(f"MASQUE TLS {name} must be inline PEM")


def _tls_alpn(tls: dict) -> list[str]:
    value = tls.get("alpn", [])
    return value.split(",") if isinstance(value, str) else _string_list(value, "ALPN")


def _validate_transport(transport: dict) -> None:
    _object(transport, "transport", {"host", "path", "user", "pass", "headers", "warp", "xmux"})
    if "xmux" in transport:
        _object(transport["xmux"], "xmux", {
            "maxConcurrency", "maxConnections", "cMaxReuseTimes", "hMaxRequestTimes",
            "hMaxReusableSecs", "hKeepAlivePeriod",
        })
    for key in ("host", "path", "user", "pass"):
        if key in transport and transport[key] != "":
            _require_text(transport[key], key)
    if transport.get("path") and not transport["path"].startswith("/"):
        raise ValueError("MASQUE path must begin with /")
    if ":" in transport.get("user", ""):
        raise ValueError("MASQUE username cannot contain a colon")
    headers = transport.get("headers", {})
    if not isinstance(headers, dict):
        raise ValueError("MASQUE headers must be an object")
    for key, value in headers.items():
        key = _require_text(key, "header name").lower()
        if value != "":
            _require_text(value, "header value")
        if key in ("host", "capsule-protocol") or (key == "authorization" and
                                                 (transport.get("user") or transport.get("pass"))):
            raise ValueError(f"Conflicting MASQUE header: {key}")
    if "warp" in transport:
        warp = _object(transport["warp"], "WARP options", {"privateKey", "publicKey", "address"})
        if transport.get("user") or transport.get("pass") or any(key.lower() == "authorization" for key in headers):
            raise ValueError("MASQUE WARP credentials cannot be combined with HTTP authentication")
        # A WARP private key may be in PEM format and therefore has line breaks.
        if not isinstance(warp.get("privateKey"), str) or not warp["privateKey"].strip():
            raise ValueError("Missing MASQUE WARP private key")
        _require_text(warp.get("publicKey"), "WARP public key")
        address = _string_list(warp.get("address"), "WARP addresses")
        if not address:
            raise ValueError("Missing MASQUE WARP tunnel addresses")
        try:
            families = {ipaddress.ip_interface(value).version for value in address}
        except ValueError:
            raise ValueError("Invalid MASQUE WARP address") from None
        if len(families) != len(address):
            raise ValueError("MASQUE WARP accepts one address per IP family")


def _make_profile(address: str, port: int, name: str, transport: dict, tls: dict, dns: list) -> dict:
    _require_text(address, "server")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid MASQUE server port")
    _validate_transport(transport)
    _validate_tls(tls)
    try:
        dns = [str(ipaddress.ip_address(server)) for server in _string_list(dns, "remote DNS servers")]
    except ValueError:
        raise ValueError("MASQUE remote DNS servers must be IP addresses") from None
    return {
        "protocol": "masque", "address": address, "port": port,
        "name": _require_text(name, "label") if name else address,
        "masqueSettings": transport, "masqueTLS": tls, "masqueRemoteDNS": dns,
    }


def import_outbounds(document: dict) -> list[dict] | None:
    """Extract native Xray MASQUE outbounds while ignoring an enclosing app config."""
    if not isinstance(document, dict):
        return None
    candidates = [document] if document.get("protocol") == "masque" else document.get("outbounds", [])
    if not isinstance(candidates, list):
        if isinstance(candidates, dict) and candidates.get("protocol") == "masque":
            raise ValueError("Xray outbounds must be a list")
        return None
    profiles = []
    for candidate in candidates:
        if not isinstance(candidate, dict) or candidate.get("protocol") != "masque":
            continue
        _object(candidate, "outbound", {"protocol", "tag", "settings", "streamSettings", "mux", "targetStrategy"})
        mux = candidate.get("mux", {})
        if not isinstance(mux, dict) or mux.get("enabled") or candidate.get("targetStrategy") not in (None, "", "AsIs"):
            raise ValueError("This MASQUE importer requires default outbound dialing and disabled mux")
        settings = _object(candidate.get("settings"), "outbound settings", {"address", "port", "remoteDNS"})
        stream = _object(candidate.get("streamSettings"), "stream",
                         {"network", "method", "security", "masqueSettings", "tlsSettings"})
        if (stream.get("method") or stream.get("network")) != "masque" or stream.get("security") != "tls":
            raise ValueError("Xray MASQUE requires the masque transport with TLS")
        profiles.append(_make_profile(settings.get("address"), settings.get("port"), candidate.get("tag"),
                                      stream.get("masqueSettings", {}), stream.get("tlsSettings", {}),
                                      settings.get("remoteDNS", [])))
    return profiles or None


def parse_xray_json(text: str) -> list[dict] | None:
    try:
        document = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return import_outbounds(document)


def parse_link(uri: str) -> dict | None:
    """Parse the v2rayNG MASQUE format, including WARP and 3x-ui Basic headers."""
    try:
        url = urlsplit(uri)
        if url.scheme != "masque":
            return None
        query = {key: items[0] for key, items in parse_qs(url.query).items()}
        if (query.get("security", "tls") != "tls" or query.get("type", "masque") != "masque" or
                any(query.get(key) in ("1", "true") for key in ("insecure", "allowInsecure", "allow_insecure"))):
            return None
        tls = {setting: query[key] for key, setting in _TLS_LINK_FIELDS.items() if query.get(key)}
        tls["alpn"] = [query.get("alpn", "h3")]
        transport = {key: query[key] for key in ("host", "path") if query.get(key)}
        if query.get("headers"):
            transport["headers"] = json.loads(query["headers"])
        userinfo, at, _ = url.netloc.rpartition("@")
        if query.get("publickey") or query.get("address") or (at and userinfo not in ("", ":")):
            transport["warp"] = {
                "privateKey": unquote(userinfo), "publicKey": query.get("publickey", ""),
                "address": _split_list(query.get("address", "")),
            }
        return _make_profile(url.hostname, url.port if url.port is not None else 443,
                             unquote(url.fragment), transport, tls, _split_list(query.get("dns", "")))
    except (TypeError, ValueError):
        return None


def _split_list(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def server_link(profile: dict) -> str:
    """Export a native profile when it can be represented losslessly as a share link."""
    transport = profile.get("masqueSettings", {})
    tls = profile.get("masqueTLS", {})
    alpn = _tls_alpn(tls) or ["h3"]
    if (set(tls) - (set(_TLS_LINK_FIELDS.values()) | {"alpn", "allowInsecure"}) or
            len(alpn) != 1 or transport.get("xmux")):
        return ""
    query = {"type": "masque", "security": "tls", "alpn": alpn[0]}
    query.update({key: tls[setting] for key, setting in _TLS_LINK_FIELDS.items() if tls.get(setting)})
    query.update({key: transport[key] for key in ("host", "path") if transport.get(key)})
    headers = dict(transport.get("headers", {}))
    if transport.get("user") or transport.get("pass"):
        userpass = f"{transport.get('user', '')}:{transport.get('pass', '')}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(userpass).decode("ascii")
    if headers:
        query["headers"] = json.dumps(headers, separators=(",", ":"), ensure_ascii=False)
    userinfo = ":"
    if warp := transport.get("warp"):
        userinfo = quote(warp["privateKey"], safe="")
        query["publickey"] = warp["publicKey"]
        query["address"] = ",".join(warp["address"])
    if profile.get("masqueRemoteDNS"):
        query["dns"] = ",".join(profile["masqueRemoteDNS"])
    address = profile["address"]
    if ":" in address and not address.startswith("["):
        address = f"[{address}]"
    name = quote(profile.get("name") or profile.get("country") or address, safe="")
    return f"masque://{userinfo}@{address}:{profile['port']}?{urlencode(query)}#{name}"


def build_outbound(profile: dict, tag: str) -> dict:
    settings = _make_profile(profile.get("address"), int(profile.get("port") or 0), "",
                             profile.get("masqueSettings", {}), profile.get("masqueTLS", {}),
                             profile.get("masqueRemoteDNS", []))
    return {
        "protocol": "masque", "tag": tag,
        "settings": {"address": settings["address"], "port": settings["port"],
                     "remoteDNS": settings["masqueRemoteDNS"]},
        "streamSettings": {
            "network": "masque", "security": "tls",
            "masqueSettings": settings["masqueSettings"], "tlsSettings": settings["masqueTLS"],
        },
    }

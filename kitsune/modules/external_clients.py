"""Adapters for the official Mieru and Juicity Windows clients."""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from ..shared.paths import CORE_DIR
from ..shared.windows_system import _hidden_kwargs


_EXE = {"mieru": "mieru.exe", "juicity": "juicity-client.exe"}
_DNS_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
_MUX = ("MULTIPLEXING_DEFAULT", "MULTIPLEXING_OFF", "MULTIPLEXING_LOW",
        "MULTIPLEXING_MIDDLE", "MULTIPLEXING_HIGH")
_HANDSHAKE = ("HANDSHAKE_DEFAULT", "HANDSHAKE_STANDARD", "HANDSHAKE_NO_WAIT")


@dataclass(frozen=True)
class ClientPlan:
    protocol: str
    executable: Path
    command: list[str]
    env: dict[str, str] | None
    port: int
    username: str
    password: str


def requires_external(profile: dict) -> bool:
    return profile.get("protocol") in _EXE


def _host(host: str) -> str:
    if not isinstance(host, str) or not host or len(host) > 253:
        raise ValueError("Invalid server hostname")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        host = host.encode("idna").decode("ascii")
        labels = host.removesuffix(".").split(".")
        if len(host) > 253 or not all(_DNS_LABEL.fullmatch(label) for label in labels):
            raise ValueError("Invalid server hostname") from None
        return host


def _address(host: str, port: int) -> str:
    host = _host(host)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid server port")
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _bind(port_spec: str | int, protocol: str) -> dict:
    if protocol not in ("TCP", "UDP"):
        raise ValueError("Mieru requires TCP or UDP for each server port")
    parts = str(port_spec).split("-")
    if len(parts) not in (1, 2) or any(not re.fullmatch(r"[0-9]{1,5}", part) for part in parts):
        raise ValueError("Invalid Mieru port or range")
    ports = [int(part) for part in parts]
    if not 1 <= ports[0] <= ports[-1] <= 65535:
        raise ValueError("Invalid Mieru port or range")
    if len(ports) == 1:
        return {"port": ports[0], "protocol": protocol}
    return {"portRange": f"{ports[0]}-{ports[1]}", "protocol": protocol}


def _endpoint(host: str, bindings: list[dict]) -> dict:
    key = "domainName"
    address = _host(host)
    try:
        ipaddress.ip_address(address)
        key = "ipAddress"
    except ValueError:
        pass
    if not bindings:
        raise ValueError("Mieru profile has no server ports")
    return {key: address, "portBindings": bindings}


def _mieru_profile(name: str, user: str, password: str, options: dict) -> dict:
    server = options["servers"][0]
    address = server.get("domainName") or server.get("ipAddress")
    binding = server["portBindings"][0]
    first_port = binding.get("port") or int(binding["portRange"].split("-", 1)[0])
    return {
        "protocol": "mieru", "address": address, "port": first_port, "name": name or address,
        "username": user, "password": password, "externalOptions": options,
    }


def _varint(data: bytes, index: int) -> tuple[int, int]:
    result = 0
    for shift in range(0, 70, 7):
        byte = data[index]
        index += 1
        result |= (byte & 127) << shift
        if byte < 128:
            return result, index
    raise ValueError("Invalid Mieru protobuf varint")


def _protobuf(data: bytes) -> dict:
    # Mieru's ClientConfig subset uses varints and length-delimited fields.
    fields = {}
    index = 0
    while index < len(data):
        key, index = _varint(data, index)
        field, wire = divmod(key, 8)
        if not field or wire not in (0, 2):
            raise ValueError("Unsupported Mieru protobuf field")
        value, index = _varint(data, index)
        if wire == 2:
            if value > len(data) - index:
                raise ValueError("Truncated Mieru share link")
            value, index = data[index:index + value], index + value
        fields.setdefault(field, []).append(value)
    return fields


def _field(fields: dict, key: int, default):
    return fields.get(key, [default])[-1]


def _text(fields: dict, key: int) -> str:
    return _field(fields, key, b"").decode("utf-8")


def _b64(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), validate=True)


def _juicity_pin(value: str) -> str:
    if not value:
        return ""
    if re.fullmatch(r"[0-9a-fA-F]{64}", value):
        digest = bytes.fromhex(value)
    else:
        digest = _b64(value.replace("-", "+").replace("_", "/"))
    if len(digest) != 32:
        raise ValueError("Invalid Juicity certificate-chain pin")
    return base64.b64encode(digest).decode("ascii")


def _parse_mieru_link(encoded: str) -> dict:
    config = _protobuf(_b64(encoded))
    profiles = [_protobuf(item) for item in config.get(1, [])]
    name = _text(config, 2)
    active = next((profile for profile in profiles if _text(profile, 1) == name), None)
    if active is None and len(profiles) == 1 and not name:
        active = profiles[0]
    if not active:
        raise ValueError("Mieru link has no active profile")
    user = _protobuf(_field(active, 2, b""))
    servers = []
    for raw_server in active.get(3, []):
        server = _protobuf(raw_server)
        bindings = []
        for raw_binding in server.get(3, []):
            binding = _protobuf(raw_binding)
            protocol = {1: "UDP", 2: "TCP"}[_field(binding, 2, 0)]
            bindings.append(_bind(_field(binding, 1, 0) or _text(binding, 3), protocol))
        servers.append(_endpoint(_text(server, 2) or _text(server, 1), bindings))
    options = {
        "servers": servers, "mtu": _field(active, 4, 1400),
        "multiplexing": _MUX[_field(_protobuf(_field(active, 5, b"")), 1, 0)],
        "handshake": _HANDSHAKE[_field(active, 6, 0)], "hashedPassword": _text(user, 3),
    }
    for field, key in ((7, "trafficPattern"), (8, "dialer")):
        if field in active:
            options[key] = base64.b64encode(_field(active, field, b"")).decode("ascii")
    return _mieru_profile(_text(active, 1), _text(user, 1), _text(user, 2), options)


def parse_link(uri: str) -> dict | None:
    """Parse common Mieru and Juicity links without invoking an external command."""
    uri = (uri or "").strip()
    if len(uri) > 64 * 1024:
        return None
    try:
        if uri.startswith("mieru://"):
            return _parse_mieru_link(uri.removeprefix("mieru://"))
        url = urlsplit(uri)
        if url.scheme not in ("mierus", "juicity") or not url.hostname:
            return None
        params = parse_qs(url.query, max_num_fields=100)
        host = _host(url.hostname)
        username, password = unquote(url.username or ""), unquote(url.password or "")
        if not username or not password:
            return None
        if url.scheme == "juicity":
            port = 443 if url.port is None else url.port
            _address(host, port)
            return {
                "protocol": "juicity", "address": host, "port": port, "name": unquote(url.fragment) or host,
                "uuid": str(uuid.UUID(username)), "password": password,
                "sni": params.get("sni", [""])[0],
                "insecure": params.get("allow_insecure", ["0"])[0].lower() in ("1", "true"),
                "externalOptions": {"pin": _juicity_pin(params.get("pinned_certchain_sha256", [""])[0]),
                                    "congestion": params.get("congestion_control", ["bbr"])[0]},
            }
        ports = params.get("port") or ([str(url.port)] if url.port else [])
        protocols = params.get("protocol") or (["TCP"] if len(ports) == 1 else [])
        bindings = [_bind(port, proto.upper()) for port, proto in zip(ports, protocols, strict=True)]
        options = {
            "servers": [_endpoint(host, bindings)],
            "mtu": int(params.get("mtu", ["1400"])[0]),
            "multiplexing": params.get("multiplexing", ["MULTIPLEXING_DEFAULT"])[0],
            "handshake": params.get("handshake-mode", ["HANDSHAKE_DEFAULT"])[0],
        }
        if "traffic-pattern" in params:
            options["trafficPattern"] = base64.b64encode(_b64(params["traffic-pattern"][0])).decode("ascii")
        return _mieru_profile(unquote(url.fragment) or params.get("profile", [host])[0], username, password, options)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def share_link(profile: dict) -> str:
    """Export a Mieru or Juicity profile without reinstating imported listener settings."""
    protocol = profile.get("protocol")
    options = profile.get("externalOptions") or {}
    name = quote(profile.get("name") or profile["address"], safe="")
    password = quote(profile.get("password") or "", safe="")
    if protocol == "juicity":
        query = urlencode({
            "congestion_control": options.get("congestion", "bbr"),
            "sni": profile.get("sni") or "", "allow_insecure": int(bool(profile.get("insecure"))),
            "pinned_certchain_sha256": options.get("pin") or "",
        })
        return f"juicity://{profile['uuid']}:{password}@{_address(profile['address'], int(profile['port']))}?{query}#{name}"
    if protocol == "mieru":
        servers = options.get("servers") or []
        if len(servers) != 1 or not password or "dialer" in options:
            remote = _mieru_config(profile, 1080, "", "")["profiles"][0]
            binary = _wire(1, _wire_profile(remote, options, profile.get("name") or "Kitsune"))
            binary += _wire(2, profile.get("name") or "Kitsune") + _wire(4, 1080)
            return "mieru://" + base64.b64encode(binary).decode("ascii")
        bindings = servers[0]["portBindings"]
        params = [("profile", profile.get("name") or "Kitsune"), ("mtu", options.get("mtu", 1400)),
                  ("multiplexing", options.get("multiplexing", "MULTIPLEXING_DEFAULT")),
                  ("handshake-mode", options.get("handshake", "HANDSHAKE_DEFAULT"))]
        if "trafficPattern" in options:
            params.append(("traffic-pattern", options["trafficPattern"]))
        for binding in bindings:
            params.extend((("port", binding.get("port") or binding["portRange"]),
                           ("protocol", binding["protocol"])))
        address = _host(profile["address"])
        if ":" in address:
            address = f"[{address}]"
        user = quote(profile["username"], safe="")
        return f"mierus://{user}:{password}@{address}?{urlencode(params)}#{name}"
    return ""


def _mieru_config(profile: dict, port: int, username: str, password: str) -> dict:
    options = profile.get("externalOptions") or {}
    stored = options.get("servers") or [_endpoint(profile["address"], [_bind(profile["port"], "TCP")])]
    servers = [_endpoint(server.get("domainName") or server.get("ipAddress"), [
        _bind(binding.get("port") or binding.get("portRange"), binding.get("protocol"))
        for binding in server["portBindings"]
    ]) for server in stored]
    mtu = options.get("mtu", 1400)
    multiplexing = options.get("multiplexing", "MULTIPLEXING_DEFAULT")
    handshake = options.get("handshake", "HANDSHAKE_DEFAULT")
    if not isinstance(mtu, int) or (mtu != 0 and not 1280 <= mtu <= 1500):
        raise ValueError("Invalid Mieru MTU")
    if multiplexing not in _MUX or handshake not in _HANDSHAKE:
        raise ValueError("Invalid Mieru MTU, multiplexing or handshake settings")
    user = {"name": profile.get("username") or ""}
    if profile.get("password"):
        user["password"] = profile["password"]
    else:
        hashed = options.get("hashedPassword") or ""
        if not re.fullmatch(r"[0-9a-fA-F]{64}", hashed):
            raise ValueError("Missing or invalid Mieru credentials")
        user["hashedPassword"] = hashed.lower()
    if not user["name"]:
        raise ValueError("Missing Mieru username")
    return {
        "activeProfile": "Kitsune", "rpcPort": 0, "socks5Port": port, "socks5ListenLAN": False,
        "loggingLevel": "WARN", "advancedSettings": {"noCheckUpdate": True},
        "socks5Authentication": [{"user": username, "password": password}],
        "profiles": [{"profileName": "Kitsune", "user": user, "servers": servers,
                      "mtu": mtu, "multiplexing": {"level": multiplexing}, "handshakeMode": handshake}],
    }


def _encode_varint(number: int) -> bytes:
    result = bytearray()
    while number > 127:
        result.append((number & 127) | 128)
        number >>= 7
    result.append(number)
    return bytes(result)


def _wire(field: int, value: str | int | bytes) -> bytes:
    if isinstance(value, int):
        return _encode_varint(field * 8) + _encode_varint(value)
    if isinstance(value, str):
        value = value.encode("utf-8")
    return _encode_varint(field * 8 + 2) + _encode_varint(len(value)) + value


def _wire_profile(remote: dict, options: dict, name: str) -> bytes:
    user = _wire(1, remote["user"]["name"])
    for key, field in (("password", 2), ("hashedPassword", 3)):
        if key in remote["user"]:
            user += _wire(field, remote["user"][key])
    profile = _wire(1, name) + _wire(2, user)
    for server in remote["servers"]:
        endpoint = _wire(2, server["domainName"]) if "domainName" in server else _wire(1, server["ipAddress"])
        for binding in server["portBindings"]:
            port = _wire(1, binding["port"]) if "port" in binding else _wire(3, binding["portRange"])
            protocol = _wire(2, {"UDP": 1, "TCP": 2}[binding["protocol"]])
            endpoint += _wire(3, port + protocol)
        profile += _wire(3, endpoint)
    profile += _wire(4, remote["mtu"])
    profile += _wire(5, _wire(1, _MUX.index(remote["multiplexing"]["level"])))
    profile += _wire(6, _HANDSHAKE.index(remote["handshakeMode"]))
    for field, key in ((7, "trafficPattern"), (8, "dialer")):
        if key in options:
            profile += _wire(field, _b64(options[key]))
    return profile


def _mieru_binary(config: dict, options: dict) -> bytes:
    profile = _wire_profile(config["profiles"][0], options, config["activeProfile"])
    auth = config["socks5Authentication"][0]
    return b"".join((
        _wire(1, profile), _wire(2, config["activeProfile"]), _wire(3, 0), _wire(4, config["socks5Port"]),
        _wire(5, _wire(1, 1)), _wire(6, 3), _wire(7, 0),
        _wire(10, _wire(1, auth["user"]) + _wire(2, auth["password"])),
    ))


def _juicity_config(profile: dict, port: int, username: str, password: str) -> dict:
    options = profile.get("externalOptions") or {}
    congestion = options.get("congestion") or "bbr"
    if congestion not in ("bbr", "cubic", "new_reno"):
        raise ValueError("Unknown Juicity congestion control")
    if not profile.get("password"):
        raise ValueError("Missing Juicity password")
    pin = _juicity_pin(options.get("pin") or "")
    return {
        "listen": f"{username}:{password}@127.0.0.1:{port}",
        "server": _address(profile["address"], int(profile["port"])),
        "uuid": str(uuid.UUID(profile["uuid"])), "password": profile["password"],
        "sni": profile.get("sni") or "", "allow_insecure": bool(profile.get("insecure")),
        "pinned_certchain_sha256": pin, "congestion_control": congestion, "log_level": "warn",
    }


def prepare_profiles(server, directory: Path, free_port: Callable[[], int]):
    """Replace external profiles with authenticated loopback SOCKS outbounds."""
    profiles = server if isinstance(server, list) else ([server] if server else [])
    transformed, plans = [], []
    reserved = set()
    for index, profile in enumerate(profiles):
        if not requires_external(profile):
            transformed.append(profile)
            continue
        protocol = profile["protocol"]
        executable = CORE_DIR / _EXE[protocol]
        if not executable.is_file():
            raise FileNotFoundError(f"{protocol} client is missing. Run python -m core.fetch_core.")
        port = free_port()
        if port in reserved:
            raise RuntimeError("Two external VPN clients were assigned the same port")
        reserved.add(port)
        username, password = "kitsune", secrets.token_hex(24)
        env, command = None, [str(executable), "run"]
        if protocol == "mieru":
            path = (directory / f"{protocol}-{index}.pb").resolve()
            config = _mieru_config(profile, port, username, password)
            env = dict(os.environ)
            env.pop("MIERU_CONFIG_JSON_FILE", None)
            env["MIERU_CONFIG_FILE"] = str(path)
            path.write_bytes(_mieru_binary(config, profile.get("externalOptions") or {}))
        else:
            path = (directory / f"{protocol}-{index}.json").resolve()
            config = _juicity_config(profile, port, username, password)
            command.extend(["-c", str(path)])
            path.write_text(json.dumps(config), encoding="utf-8")
        plans.append(ClientPlan(protocol, executable, command, env, port, username, password))
        outbound = {"protocol": "socks", "address": "127.0.0.1", "port": port,
                    "username": username, "password": password}
        if protocol == "mieru":
            # UDP ASSOCIATE in Mieru 3.40.0 opens a wildcard listener without source filtering.
            # This limits the local SOCKS hop; the Mieru transport still uses the link's TCP or UDP.
            outbound["socksNetwork"] = "tcp"
        transformed.append(outbound)
    return (transformed if isinstance(server, list) else (transformed[0] if transformed else server)), plans


def _socks_reply(conn: socket.socket, size: int) -> bytes:
    result = b""
    while len(result) < size:
        data = conn.recv(size - len(result))
        if not data:
            raise ConnectionError("SOCKS connection closed")
        result += data
    return result


def wait_for_auth(plan: ClientPlan, proc: subprocess.Popen) -> None:
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise ValueError(f"{plan.protocol} runtime rejected the profile or its listener")
        try:
            conn = socket.create_connection(("127.0.0.1", plan.port), timeout=0.15)
        except OSError:
            time.sleep(0.04)
            continue
        with conn:
            conn.sendall(b"\x05\x02\x00\x02")
            if _socks_reply(conn, 2) != b"\x05\x02":
                raise ConnectionError(f"{plan.protocol} listener did not require authentication")
            # Mieru dials upstream immediately after successful authentication.
            user = plan.username.encode("ascii")
            password = ("!" + plan.password).encode("ascii")
            conn.sendall(bytes((1, len(user))) + user + bytes((len(password),)) + password)
            version, status = _socks_reply(conn, 2)
            if version != 1 or status == 0:
                raise ConnectionError(f"{plan.protocol} listener accepted invalid credentials")
        return
    raise TimeoutError(f"{plan.protocol} SOCKS listener failed to start")


def validate_profile(profile: dict, directory: Path, free_port: Callable[[], int]) -> dict:
    """Verify local configuration and listener readiness without a remote dial."""
    transformed, plans = prepare_profiles(profile, directory, free_port)
    for plan in plans:
        proc = subprocess.Popen(plan.command, env=plan.env, cwd=directory, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_hidden_kwargs())
        try:
            wait_for_auth(plan, proc)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
    return transformed

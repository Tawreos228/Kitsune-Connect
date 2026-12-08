"""Import standalone sing-box profiles without replacing Kitsune's runtime config."""

import hashlib
import json
from urllib.parse import urlparse

from ..shared.paths import state_dir


_OUTBOUNDS = frozenset({
    "anytls", "http", "hysteria", "hysteria2", "naive", "shadowsocks", "shadowtls",
    "snell", "socks", "ssh", "trojan", "tuic", "vless", "vmess",
})
_ENDPOINTS = frozenset({"openconnect", "openvpn-client", "tailscale", "wireguard"})
_SESSION_ONLY = frozenset({"openconnect", "openvpn-client", "tailscale"})
_CONTROL = frozenset({"block", "direct", "dns", "selector", "urltest"})
_EXTERNAL_FIELDS = frozenset({
    "detour", "domain_resolver", "dialer_proxy", "proxy", "network_namespace",
    "state_directory", "working_directory", "config_file", "command", "script", "binary", "executable",
    "system", "system_interface", "ssh_server", "advertise_routes", "advertise_exit_node",
})
MAX_PROFILE_FILE = 2 * 1024 * 1024


def starts_tunnel(profile: dict) -> bool:
    return profile.get("nativeSection") == "endpoints" and profile.get("protocol") in _SESSION_ONLY


def _validate_tailscale(options: dict) -> None:
    if not isinstance(options.get("exit_node"), str) or not options["exit_node"].strip():
        raise ValueError("A Tailscale profile requires an explicit exit_node")
    if not isinstance(options.get("auth_key"), str) or not options["auth_key"].strip():
        raise ValueError("A Tailscale profile requires a node auth_key")
    if any(options.get(key) for key in ("advertise_tags", "relay_server_port", "relay_server_static_endpoints")):
        raise ValueError("Kitsune uses Tailscale as an exit-node client")
    control_url = options.get("control_url")
    if control_url:
        parsed = urlparse(str(control_url))
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("The Tailscale control_url must use HTTPS")


def _check_standalone(value) -> None:
    if isinstance(value, dict):
        for key, entry in value.items():
            if entry and (key in _EXTERNAL_FIELDS or key.endswith(("_path", "_file", "_directory"))):
                raise ValueError(f"Native profile must be self-contained. Unsupported setting: {key}")
            _check_standalone(entry)
    elif isinstance(value, list):
        for entry in value:
            _check_standalone(entry)


def import_profiles(text: str) -> list[dict]:
    try:
        document = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid sing-box profile JSON") from exc
    if not isinstance(document, dict):
        raise ValueError("Expected a sing-box profile object")
    if "type" in document:
        if not isinstance(document["type"], str):
            raise ValueError("Invalid sing-box profile type")
        section = "endpoints" if document["type"] in _ENDPOINTS else "outbounds"
        document = {section: [document]}

    profiles = []
    tagged: dict[str, dict] = {}
    entries = document.get("outbounds", [])
    if not isinstance(entries, list):
        raise ValueError("Expected a list in outbounds")
    for item in entries:
        if isinstance(item, dict) and isinstance(item.get("tag"), str) and item["tag"]:
            if item["tag"] in tagged:
                raise ValueError("Duplicate sing-box outbound tag")
            tagged[item["tag"]] = item
    referenced = {item["detour"] for item in entries if isinstance(item, dict)
                  and isinstance(item.get("detour"), str) and item["detour"]}
    for section, allowed in (("outbounds", _OUTBOUNDS), ("endpoints", _ENDPOINTS)):
        entries = document.get(section, [])
        if not isinstance(entries, list):
            raise ValueError(f"Expected a list in {section}")
        for item in entries:
            if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                raise ValueError(f"Invalid sing-box entry in {section}")
            protocol = item["type"]
            if section == "outbounds" and protocol in _CONTROL:
                continue
            if protocol not in allowed:
                raise ValueError(f"Unsupported sing-box profile: {protocol}")
            label = item.get("tag") or ""
            if not isinstance(label, str):
                raise ValueError("Invalid sing-box profile tag")
            options, chain = _split_chain(item, tagged)
            if label in referenced:
                continue
            try:
                _check_standalone(options)
                if protocol == "tailscale":
                    _validate_tailscale(options)
                for dependency in chain:
                    _check_standalone(dependency)
            except RecursionError as exc:
                raise ValueError("Sing-box profile is nested too deeply") from exc
            address = str(item.get("server") or item.get("exit_node") or label or protocol)
            profiles.append({
                "protocol": protocol, "name": label or address,
                "address": address, "port": item["server_port"] if type(item.get("server_port")) is int else 0,
                "nativeSection": section, "nativeOptions": options, "nativeChain": chain,
            })
    if not profiles:
        raise ValueError("No supported standalone outbound or endpoint in this file")
    return profiles


def _split_chain(item: dict, tagged: dict[str, dict]) -> tuple[dict, list[dict]]:
    options = {key: value for key, value in item.items() if key not in ("tag", "detour")}
    chain, seen = [], set()
    target = item.get("detour")
    while target:
        if not isinstance(target, str) or target in seen or target not in tagged:
            raise ValueError("Sing-box detour must reference an outbound in the same file without loops")
        seen.add(target)
        next_outbound = tagged[target]
        if next_outbound.get("type") not in _OUTBOUNDS:
            raise ValueError("Sing-box detours require supported proxy outbounds")
        chain.append({key: value for key, value in next_outbound.items() if key not in ("tag", "detour")})
        target = next_outbound.get("detour")
    return options, chain


def build_member(profile: dict, tag: str) -> tuple[dict | None, dict | None]:
    section = profile["nativeSection"]
    options = profile["nativeOptions"]
    allowed = _ENDPOINTS if section == "endpoints" else _OUTBOUNDS if section == "outbounds" else ()
    if not isinstance(options, dict) or options.get("type") not in allowed:
        raise ValueError("Invalid native sing-box profile")
    _check_standalone(options)
    member = {**options, "tag": tag}
    if options["type"] == "tailscale":
        _validate_tailscale(options)
        identity = str(profile.get("id") or profile.get("name") or options["exit_node"])
        key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        directory = state_dir() / "tailscale" / key
        member["state_directory"] = str(directory)
        member["taildrop_directory"] = str(directory / "taildrop")
    if profile.get("nativeChain"):
        member["detour"] = f"{tag}-chain-0"
    return (None, member) if section == "endpoints" else (member, None)


def build_chain(profile: dict, tag: str) -> list[dict]:
    chain = profile.get("nativeChain") or []
    members = []
    for index, outbound in enumerate(chain):
        if not isinstance(outbound, dict) or outbound.get("type") not in _OUTBOUNDS:
            raise ValueError("Invalid native sing-box detour")
        _check_standalone(outbound)
        member = {**outbound, "tag": f"{tag}-chain-{index}"}
        if index + 1 < len(chain):
            member["detour"] = f"{tag}-chain-{index + 1}"
        members.append(member)
    return members

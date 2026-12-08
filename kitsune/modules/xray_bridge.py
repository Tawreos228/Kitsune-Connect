"""Adapt Xray-specific profiles to authenticated loopback SOCKS outbounds."""

import json
import secrets
import subprocess
from pathlib import Path

from ..shared.paths import CORE_DIR
from ..shared.windows_system import _hidden_kwargs
from . import masque_profiles


XRAY_EXE = CORE_DIR / "xray.exe"
_XHTTP = {"xhttp", "splithttp"}
_NETWORKS = {"tcp": "raw", "raw": "raw", "ws": "ws", "grpc": "grpc", "httpupgrade": "httpupgrade"}


def requires_xray(profile: dict) -> bool:
    protocol = profile.get("protocol")
    if protocol == "masque":
        return True
    return protocol in ("vless", "vmess", "trojan") and (
        profile.get("transport") in _XHTTP
        or (protocol == "vless" and profile.get("encryption") not in ("", "none", None))
    )


def _validate_extra(value) -> None:
    if isinstance(value, dict):
        for key, entry in value.items():
            lowered = key.lower().replace("_", "")
            if entry and (lowered.endswith(("file", "filepath", "directory"))
                          or lowered in ("dialerproxy", "script", "command", "executable")):
                raise ValueError(f"Unsupported field in XHTTP settings: {key}")
            _validate_extra(entry)
    elif isinstance(value, list):
        for entry in value:
            _validate_extra(entry)


def _outbound(profile: dict, tag: str) -> dict:
    protocol = profile["protocol"]
    if protocol == "masque":
        return masque_profiles.build_outbound(profile, tag)
    transport = profile.get("transport") or "tcp"
    remote = {"address": profile["address"], "port": int(profile["port"])}
    if protocol == "trojan":
        remote["password"] = profile.get("password", "")
        settings = {"servers": [remote]}
    else:
        user = {"id": profile.get("uuid", "")}
        if protocol == "vless":
            user["encryption"] = profile.get("encryption") or "none"
            if profile.get("flow"):
                user["flow"] = profile["flow"]
        else:
            user["security"] = profile.get("vmessSecurity") or "auto"
        remote["users"] = [user]
        settings = {"vnext": [remote]}

    stream = {}
    if transport in _XHTTP:
        stream["network"] = "xhttp"
        stream["xhttpSettings"] = {
            "path": profile.get("path") or "/", "host": profile.get("host") or "",
            "mode": profile.get("xhttpMode") or "auto",
        }
        if profile.get("xhttpExtra"):
            _validate_extra(profile["xhttpExtra"])
            stream["xhttpSettings"]["extra"] = profile["xhttpExtra"]
    elif transport in _NETWORKS:
        stream["network"] = _NETWORKS[transport]
        host, path = profile.get("host") or "", profile.get("path") or "/"
        if transport == "ws":
            stream["wsSettings"] = {"path": path, "headers": {"Host": host} if host else {}}
        elif transport == "grpc":
            stream["grpcSettings"] = {"serviceName": profile.get("serviceName") or "",
                                       "multiMode": profile.get("grpcMode") == "multi"}
        elif transport == "httpupgrade":
            stream["httpupgradeSettings"] = {"path": path, "host": host}
    else:
        raise ValueError(f"Unsupported Xray transport: {transport}")

    if profile.get("reality"):
        stream["security"] = "reality"
        stream["realitySettings"] = {
            "serverName": profile.get("sni") or profile["address"],
            "fingerprint": profile.get("fp") or "chrome",
            "password": profile.get("pbk") or "",
            "shortId": profile.get("sid") or "",
            "spiderX": profile.get("spx") or "",
        }
    elif profile.get("tls"):
        stream["security"] = "tls"
        stream["tlsSettings"] = {
            "serverName": profile.get("sni") or profile["address"],
            "fingerprint": profile.get("fp") or "chrome",
            "allowInsecure": bool(profile.get("insecure")),
        }
        if profile.get("alpn"):
            alpn = profile["alpn"]
            stream["tlsSettings"]["alpn"] = alpn.split(",") if isinstance(alpn, str) else alpn
    return {"protocol": protocol, "tag": tag, "settings": settings, "streamSettings": stream}


def prepare_profiles(server, directory: Path, free_port) -> tuple[object, Path | None, list[int]]:
    profiles = server if isinstance(server, list) else ([server] if server else [])
    if not any(requires_xray(profile) for profile in profiles):
        return server, None, []
    if not XRAY_EXE.is_file():
        raise FileNotFoundError("Xray core is required for this profile. Run python -m core.fetch_core.")

    transformed, inbounds, outbounds, rules, ports = [], [], [], [], []
    for profile in profiles:
        if not requires_xray(profile):
            transformed.append(profile)
            continue
        port = free_port()
        while port in ports:
            port = free_port()
        ports.append(port)
        ingress, egress = f"in-{len(ports)}", f"out-{len(ports)}"
        username, password = "kitsune", secrets.token_urlsafe(24)
        inbounds.append({
            "listen": "127.0.0.1", "port": port, "protocol": "socks", "tag": ingress,
            "settings": {"auth": "password", "accounts": [{"user": username, "pass": password}], "udp": True},
        })
        outbounds.append(_outbound(profile, egress))
        rules.append({"type": "field", "inboundTag": [ingress], "outboundTag": egress})
        transformed.append({"protocol": "socks", "address": "127.0.0.1", "port": port,
                            "username": username, "password": password})
    config = directory / "xray.json"
    config.write_text(json.dumps({
        "log": {"loglevel": "warning"}, "inbounds": inbounds, "outbounds": outbounds,
        "routing": {"rules": rules},
    }), encoding="utf-8")
    return transformed if isinstance(server, list) else transformed[0], config, ports


def check_xray(config: Path) -> None:
    result = subprocess.run([str(XRAY_EXE), "run", "-test", "-c", str(config)],
                            capture_output=True, encoding="utf-8", errors="replace",
                            timeout=10, **_hidden_kwargs())
    if result.returncode:
        lines = (result.stdout + result.stderr).splitlines()
        raise ValueError(lines[-1] if lines else "Invalid Xray profile")

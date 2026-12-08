"""Build the sing-box configuration from profiles and routing settings."""

from __future__ import annotations

from ..shared.paths import CORE_DIR
from .amneziawg import parse_awg_header
from . import native_profiles


MIXED_PORT = 2080
PROXY_TAG = "proxy"
_RULESETS_DIR = CORE_DIR / "rulesets"

# базы для bundled-подобных rule-set'ов (тянутся ядром по требованию)
_GEOSITE_URL = "https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/geosite-{}.srs"
_GEOIP_URL = "https://raw.githubusercontent.com/SagerNet/sing-geoip/rule-set/geoip-{}.srs"

_MUX_PROTOS = {0: "smux", 1: "yamux", 2: "h2mux"}


def _tls_block(s: dict, *, use_utls: bool) -> dict | None:
    if not s.get("tls"):
        return None
    tls = {
        "enabled": True,
        "server_name": s.get("sni") or s.get("address", ""),
    }
    if use_utls:
        tls["utls"] = {"enabled": True, "fingerprint": s.get("fp") or "chrome"}
    # ALPN — для VLESS/Trojan если задан явно (для TUIC/HY2 setа в build_outbound)
    if s.get("alpn"):
        alpn = s["alpn"]
        if isinstance(alpn, str):
            alpn = [a.strip() for a in alpn.split(",") if a.strip()]
        if alpn:
            tls["alpn"] = alpn
    if s.get("insecure"):
        tls["insecure"] = True
    if s.get("reality"):
        # sing-box принимает только public_key + short_id. spx (SpiderX) — xray-специфичный
        # параметр, sing-box обрабатывает spider-path серверной стороной, у клиента он не нужен.
        # Парсим из URL для совместимости с экспортом, но в outbound не пишем.
        tls["reality"] = {
            "enabled": True,
            "public_key": s.get("pbk", ""),
            "short_id": s.get("sid", ""),
        }
    return tls


def _transport_block(s: dict) -> dict | None:
    t = s.get("transport") or "tcp"
    if t == "ws":
        tr = {"type": "ws", "path": s.get("path") or "/"}
        if s.get("host"):
            tr["headers"] = {"Host": s["host"]}
        return tr
    if t == "grpc":
        tr = {"type": "grpc", "service_name": s.get("serviceName") or ""}
        # gun — стандарт, multi — мультиплексирование на один поток
        if s.get("grpcMode") == "multi":
            tr["permit_without_stream"] = True
        return tr
    if t == "httpupgrade":
        tr = {"type": "httpupgrade", "path": s.get("path") or "/"}
        if s.get("host"):
            tr["host"] = s["host"]
        return tr
    if t in ("tcp", "raw"):
        return None
    raise ValueError(f"Unsupported sing-box transport: {t}")


def build_outbound(s: dict) -> dict:
    """Профиль (наш словарь) -> sing-box outbound (tag=proxy)."""
    proto = (s.get("protocol") or "vless").lower()
    base = {"tag": "proxy", "server": s.get("address", ""), "server_port": int(s.get("port") or 443)}
    if proto in ("anytls", "naive", "socks", "http"):
        outbound = {"type": proto, **base}
        if proto != "anytls" and s.get("username"):
            outbound["username"] = s["username"]
        if s.get("password"):
            outbound["password"] = s["password"]
        if proto == "socks":
            outbound["version"] = s.get("socksVersion") or "5"
            if s.get("socksNetwork"):
                outbound["network"] = s["socksNetwork"]
        elif proto == "naive":
            outbound["quic"] = bool(s.get("quic"))
        elif proto == "http" and s.get("path"):
            outbound["path"] = s["path"]
        if proto in ("anytls", "naive") or (proto == "http" and s.get("tls")):
            outbound["tls"] = {"enabled": True, "server_name": s.get("sni") or base["server"]}
            if s.get("insecure"):
                outbound["tls"]["insecure"] = True
        return outbound
    # QUIC outbounds require the native TLS stack.
    tls = _tls_block(s, use_utls=proto not in ("hysteria2", "tuic"))
    tr = _transport_block(s)

    if proto == "vless":
        ob = {"type": "vless", **base, "uuid": s.get("uuid", "")}
        if s.get("flow"):
            ob["flow"] = s["flow"]
        if s.get("encryption") and s["encryption"] != "none":
            raise ValueError("This sing-box build does not support VLESS encryption")
    elif proto == "vmess":
        ob = {"type": "vmess", **base, "uuid": s.get("uuid", ""),
              "security": s.get("vmessSecurity") or "auto"}
        if s.get("alterId"):
            ob["alter_id"] = int(s["alterId"])
    elif proto == "trojan":
        ob = {"type": "trojan", **base, "password": s.get("password", "")}
    elif proto == "shadowsocks":
        ob = {"type": "shadowsocks", **base,
              "method": s.get("method") or "aes-256-gcm", "password": s.get("password", "")}
        # SOLT plugins из clash подписок: obfs-local / v2ray-plugin / shadow-tls.
        # sing-box принимает их через поля plugin + plugin_opts (query-string).
        if s.get("ssPlugin"):
            ob["plugin"] = s["ssPlugin"]
            if s.get("ssPluginOpts"):
                ob["plugin_opts"] = s["ssPluginOpts"]
    elif proto == "tuic":
        # TUIC v5 — поверх QUIC. uuid + password = креды; congestion_control + udp_relay_mode
        # — performance-параметры; ALPN обязателен и должен совпадать с сервером.
        ob = {
            "type": "tuic", **base,
            "uuid": s.get("uuid", ""),
            "password": s.get("password", ""),
        }
        if s.get("congestion"):
            ob["congestion_control"] = s["congestion"]    # bbr / cubic / new_reno
        if s.get("udpRelayMode"):
            ob["udp_relay_mode"] = s["udpRelayMode"]      # native / quic
        if s.get("zeroRtt"):
            ob["zero_rtt_handshake"] = True
        # TLS-блок: server_name/alpn/insecure берутся из дикта, всё остальное — из _tls_block
        ob["tls"] = tls or {"enabled": True}
        alpn = s.get("alpn") or ["h3"]
        if isinstance(alpn, str):
            alpn = [a.strip() for a in alpn.split(",") if a.strip()]
        ob["tls"]["alpn"] = alpn
        if s.get("sni") and not s.get("disableSni"):
            ob["tls"]["server_name"] = s["sni"]
        elif s.get("disableSni"):
            ob["tls"].pop("server_name", None)
        if s.get("insecure"):
            ob["tls"]["insecure"] = True
        return ob
    elif proto == "hysteria2":
        # Hysteria 2 — QUIC + brutal congestion + opt obfs salamander.
        # Поддерживается port hopping: список диапазонов в server_ports вместо server_port.
        ob = {
            "type": "hysteria2", **base,
            "password": s.get("password", ""),
        }
        ports = s.get("ports")
        if ports and isinstance(ports, list):
            # server_ports конфликтует с server_port — убираем последний
            ob.pop("server_port", None)
            ob["server_ports"] = ports
        # obfs — опционально, тип salamander поверх UDP
        if s.get("obfsPassword"):
            ob["obfs"] = {
                "type": s.get("obfsType") or "salamander",
                "password": s["obfsPassword"],
            }
        # rate hints (для congestion-планирования)
        if s.get("upMbps"):
            try: ob["up_mbps"] = int(s["upMbps"])
            except ValueError: pass
        if s.get("downMbps"):
            try: ob["down_mbps"] = int(s["downMbps"])
            except ValueError: pass
        ob["tls"] = tls or {"enabled": True}
        if s.get("sni") and "server_name" not in ob["tls"]:
            ob["tls"]["server_name"] = s["sni"]
        if s.get("insecure"):
            ob["tls"]["insecure"] = True
        # pinSHA256 — сохраняется в сервер-dict, но не пропагируется в outbound:
        # sing-box не имеет прямого поля под SHA256-pin (использует tls.certificate с PEM).
        # Парсим из URL для дальнейших ревизий, без поломки текущего конфига.
        return ob
    else:
        raise ValueError(f"Unsupported sing-box protocol: {proto}")

    if tls:
        ob["tls"] = tls
    if tr:
        ob["transport"] = tr
    return ob


def _dns_server(addr: str, tag: str, detour: str | None) -> dict:
    """Адрес DNS (URL или IP) -> sing-box DNS server (новый формат 1.12+)."""
    addr = (addr or "").strip()
    if "://" in addr:
        scheme, rest = addr.split("://", 1)
    else:
        scheme, rest = "udp", addr
    scheme = scheme.lower()
    path = ""
    host = rest
    if "/" in rest:
        host, tail = rest.split("/", 1)
        path = "/" + tail
    typ = {"https": "https", "h3": "h3", "tls": "tls",
           "quic": "quic", "udp": "udp", "tcp": "tcp"}.get(scheme, "udp")
    srv: dict = {"tag": tag, "type": typ, "server": host or "1.1.1.1"}
    if typ in ("https", "h3") and path and path != "/":
        srv["path"] = path
    if detour:
        srv["detour"] = detour
    return srv


def _dns_block(server: dict | None, settings: dict) -> dict:
    """DNS-секция: удалённый (через proxy) + прямой + опц. fake-ip.

    Важно: detour на ПУСТОЙ direct-outbound в sing-box 1.13 — фатальная ошибка рантайма,
    поэтому для прямого DNS detour не ставим (маршрутизируется напрямую по умолчанию)."""
    remote = _dns_server(settings.get("dnsRemote") or "https://1.1.1.1/dns-query",
                         "remote", "proxy" if server else None)
    direct = _dns_server(settings.get("dnsDirect") or "223.5.5.5", "direct", None)
    servers = [remote, direct]
    rules = []
    if settings.get("fakeip"):
        servers.append({"tag": "fakeip", "type": "fakeip",
                        "inet4_range": "198.18.0.0/15", "inet6_range": "fc00::/18"})
        rules.append({"query_type": ["A", "AAAA"], "server": "fakeip"})
    return {"servers": servers, "rules": rules, "final": "remote"}


def _ruleset_def(tag: str, detour: str | None) -> dict:
    """tag вида geosite-ru / geoip-ru -> rule-set definition.
    Если есть локальный файл в core/rulesets/<tag>.srs — используем его (offline-ready,
    устойчивость к недоступности github). Иначе — remote с download_detour."""
    local = _RULESETS_DIR / f"{tag}.srs"
    if local.exists():
        return {"type": "local", "tag": tag, "format": "binary", "path": str(local)}
    # fallback на github (старое поведение)
    if tag.startswith("geosite-"):
        url = _GEOSITE_URL.format(tag[len("geosite-"):])
    else:
        url = _GEOIP_URL.format(tag[len("geoip-"):])
    d = {"type": "remote", "tag": tag, "format": "binary", "url": url}
    if detour:
        d["download_detour"] = detour
    return d


def _user_rule(r: dict, rule_sets: set) -> dict | None:
    """Правило из UI ({type,value,action}) -> sing-box route rule."""
    typ = (r.get("type") or "").lower()
    val = str(r.get("value") or "").strip()
    act = (r.get("action") or "proxy").lower()
    if not val:
        return None
    rule: dict = {}
    if typ == "domain":
        if val.startswith("*."):
            rule["domain_suffix"] = [val[1:]]
        elif val.startswith("."):
            rule["domain_suffix"] = [val]
        else:
            rule["domain"] = [val]
    elif typ == "geosite":
        tag = "geosite-" + val.lower()
        rule_sets.add(tag)
        rule["rule_set"] = [tag]
    elif typ == "geoip":
        tag = "geoip-" + val.lower()
        rule_sets.add(tag)
        rule["rule_set"] = [tag]
    elif typ == "ip":
        rule["ip_cidr"] = [val if "/" in val else val + "/32"]
    elif typ == "process":
        rule["process_name"] = [val]
    elif typ == "port":
        try:
            rule["port"] = [int(val)]
        except ValueError:
            return None
    else:
        return None
    if act == "block":
        rule["action"] = "reject"
    else:
        rule["outbound"] = "proxy" if act == "proxy" else "direct"
    return rule


def _route_block(server: dict | None, settings: dict) -> dict:
    """route-секция из UI-настроек: sniff/hijack-dns/LAN/правила/RU/adblock/final."""
    rules: list = []
    rule_sets: set = set()
    proxy_all = bool(settings.get("rtProxyAll"))

    if settings.get("tun") and settings.get("_bridge_processes"):
        rules.append({"process_path": settings["_bridge_processes"], "outbound": "direct"})
    if settings.get("sniff", True):
        rules.append({"action": "sniff"})
    # Перехват DNS: по порту 53 (надёжно для TUN-UDP, без зависимости от сниффа) + по протоколу.
    rules.append({"port": 53, "action": "hijack-dns"})
    rules.append({"protocol": "dns", "action": "hijack-dns"})
    if settings.get("rtLan", True):
        rules.append({"ip_is_private": True, "outbound": "direct"})

    for r in settings.get("routeRules") or []:
        ur = _user_rule(r, rule_sets)
        if not ur:
            continue
        # "Проксировать всё" игнорирует пользовательские обходы (direct), но не block
        if proxy_all and ur.get("outbound") == "direct":
            continue
        rules.append(ur)

    if settings.get("rtRegionDirect", True) and not proxy_all:
        rule_sets.update(("geosite-category-ru", "geoip-ru"))
        rules.append({"rule_set": ["geosite-category-ru", "geoip-ru"], "outbound": "direct"})
    if settings.get("rtAdblock"):
        rule_sets.add("geosite-category-ads-all")
        rules.append({"rule_set": ["geosite-category-ads-all"], "action": "reject"})

    rt_final = int(settings.get("rtFinal", 0) or 0)
    final = "direct" if rt_final == 1 else "proxy"
    if rt_final == 2:                       # «Блок»: всё неучтённое — отклонять
        rules.append({"action": "reject"})

    block: dict = {
        "rules": rules,
        "final": final if server else "direct",
        "default_domain_resolver": {"server": "direct"},
    }
    if rule_sets:
        detour = "proxy" if server else None
        block["rule_set"] = [_ruleset_def(t, detour) for t in sorted(rule_sets)]
    return block


def _tun_inbound(settings: dict) -> dict:
    """TUN inbound (системный туннель). Требует прав администратора в рантайме."""
    stack = {0: "gvisor", 1: "system", 2: "mixed"}.get(
        int(settings.get("tunStack", 0) or 0), "gvisor")
    try:
        mtu = int(settings.get("mtu") or 9000)
    except (TypeError, ValueError):
        mtu = 9000
    return {
        "type": "tun",
        "tag": "tun-in",
        "address": ["172.18.0.1/30", "fdfe:dcba:9876::1/126"],
        "mtu": mtu,
        "auto_route": True,
        # strict_route=true на Windows форсит локальный DNS в туннель через WFP и ломает резолвинг —
        # по умолчанию выключено (auto_route и так захватывает трафик, DNS работает через hijack).
        "strict_route": bool(settings.get("strictRoute", False)),
        "stack": stack,
    }


def parse_wireguard_conf(text: str) -> dict | None:
    """Парсит WireGuard .conf (стандартный INI-формат) в server-dict, который понимает
    Backend._make_server / _wireguard_endpoint. Минимум для валидного сервера:
    PrivateKey в [Interface] + PublicKey + Endpoint в [Peer]. Возвращает None если что-то критичное
    отсутствует."""
    import configparser
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        cp.read_string(text)
    except Exception:
        return None
    # WG может писать секции с разным регистром — нормализуем
    sections = {s.lower(): s for s in cp.sections()}
    if "interface" not in sections or "peer" not in sections:
        return None
    iface = cp[sections["interface"]]
    peer = cp[sections["peer"]]
    endpoint = (peer.get("Endpoint") or peer.get("endpoint") or "").strip()
    if not endpoint or ":" not in endpoint:
        return None
    host, _, port_str = endpoint.rpartition(":")
    try:
        port = int(port_str)
    except ValueError:
        return None
    out = {
        "protocol": "wireguard",
        "address":  host,
        "port":     port,
        "wgKey":    (iface.get("PrivateKey") or iface.get("privatekey") or "").strip(),
        "peerKey":  (peer.get("PublicKey") or peer.get("publickey") or "").strip(),
        "name":     host,
    }
    addr = (iface.get("Address") or iface.get("address") or "").strip()
    if addr:
        out["localAddr"] = addr
    dns = (iface.get("DNS") or iface.get("dns") or "").strip()
    if dns:
        out["wgDns"] = dns           # для AWG-туннеля важно эмитить DNS, иначе leak через system DNS
    allowed = (peer.get("AllowedIPs") or peer.get("allowedips") or "").strip()
    if allowed:
        out["allowedIps"] = allowed
    psk = (peer.get("PresharedKey") or peer.get("presharedkey") or "").strip()
    if psk:
        out["psk"] = psk
    keep = (peer.get("PersistentKeepalive") or peer.get("persistentkeepalive") or "").strip()
    if keep:
        try: out["keepAlive"] = int(keep)
        except ValueError: pass
    mtu = (iface.get("MTU") or iface.get("mtu") or "").strip()
    if mtu:
        try:
            out["mtu"] = int(mtu)
        except ValueError:
            pass

    # AmneziaWG 2.0 obfuscation поля в [Interface]: Jc/Jmin/Jmax (junk packets),
    # S0-S4 (random prefix sizes), H1-H4 (dynamic headers), I1-I5 (signature/CPS packets).
    def _ci(d, *keys):
        for k in keys:
            v = d.get(k)
            if v is not None:
                return str(v).strip()
        return ""

    for fld in ("Jc", "Jmin", "Jmax", "S0", "S1", "S2", "S3", "S4",
                "H1", "H2", "H3", "H4"):
        v = _ci(iface, fld, fld.lower(), fld.upper())
        if v:
            try:
                out[fld.lower()] = parse_awg_header(v) if fld.startswith("H") else int(v)
            except ValueError:
                return None
    for fld in ("I1", "I2", "I3", "I4", "I5"):
        v = _ci(iface, fld, fld.lower(), fld.upper())
        if v:
            out[fld.lower()] = v

    if not (out["wgKey"] and out["peerKey"]):
        return None
    return out


def _wireguard_endpoint(s: dict) -> dict:
    """Профиль WireGuard -> sing-box endpoint (в 1.11+ WG живёт в секции `endpoints`, не `outbounds`).
    Минимум для рабочего соединения: server+port, private_key (wgKey), peer_public_key (peerKey)."""
    try:
        mtu = int(s.get("mtu") or 1420)
    except (TypeError, ValueError):
        mtu = 1420
    local = s.get("localAddr") or "172.16.0.2/32"
    allowed = s.get("allowedIps") or "0.0.0.0/0"
    addrs_raw = [a.strip() for a in (local.split(",") if isinstance(local, str) else local) if a.strip()]
    allowed_list = [a.strip() for a in (allowed.split(",") if isinstance(allowed, str) else allowed) if a.strip()]
    # WG .conf разрешает Address без CIDR (просто IP), sing-box endpoint требует prefix.
    # IPv6 detect по ':' — для IPv4 добавляем /32, для IPv6 /128.
    def _ensure_cidr(a: str) -> str:
        return a if "/" in a else (a + ("/128" if ":" in a else "/32"))
    addrs = [_ensure_cidr(a) for a in addrs_raw]
    peer = {
        "address": s.get("address", ""),
        "port": int(s.get("port") or 51820),
        "public_key": s.get("peerKey", ""),
        "allowed_ips": allowed_list,
    }
    if s.get("psk"):
        peer["pre_shared_key"] = s["psk"]
    ep = {
        "type": "wireguard",
        "tag": "proxy",
        "address": addrs,
        "private_key": s.get("wgKey", ""),
        "mtu": mtu,
        "peers": [peer],
    }
    # AmneziaWG-поля (jc/jmin/jmax/s0-s4/h1-h4/i1-i5) парсер сохраняет в server-dict для
    # будущей поддержки, но в JSON НЕ эмитим: upstream sing-box их не знает (unknown field
    # → конфиг отклоняется). AWG-runtime в Kitsune отложен на v0.5+ через отдельный
    # amneziawg-go-демон. Сейчас при попытке подключения к AWG-серверу sing-box стартует
    # как обычный WG — без обфускации (DPI вероятно дропнет, но handshake может пройти
    # если сервер также слушает классический WG-режим).
    return ep


def server_tag(idx: int) -> str:
    """Стабильный тег для outbound сервера по индексу. Используется и в gen_config, и в clash_select."""
    return f"srv-{idx}"


def _build_server_member(s: dict, tag: str, settings: dict) -> tuple[dict | None, dict | None]:
    """Один сервер → (outbound, endpoint). Один из них None (WG в endpoints, остальное в outbounds)."""
    if s.get("nativeOptions"):
        return native_profiles.build_member(s, tag)
    proto = (s.get("protocol") or "vless").lower()
    if proto == "wireguard":
        ep = _wireguard_endpoint(s)
        ep["tag"] = tag
        return None, ep
    ob = build_outbound(s)
    ob["tag"] = tag
    if settings.get("mux") and proto in ("vless", "vmess", "trojan", "shadowsocks"):
        ob["multiplex"] = {
            "enabled": True,
            "protocol": _MUX_PROTOS.get(int(settings.get("muxProto", 0) or 0), "smux"),
            "max_streams": 8,
        }
    return ob, None


def gen_config(server, settings: dict | None = None,
               mixed_port: int = MIXED_PORT) -> dict:
    """Полный sing-box конфиг. `server` может быть:
      - dict — одиночный профиль (тег outbound = 'proxy', как раньше);
      - list[dict] — несколько профилей; собирается selector-outbound 'proxy' с member-тегами
        srv-0..srv-N, активный = activeIdx из settings. Переключение на лету через `clash_select`.

    settings: portMixed, sniff, mux, muxProto, fakeip, dnsRemote, dnsDirect, rtLan, rtRegionDirect,
    rtAdblock, rtProxyAll, rtFinal, routeRules=[{type,value,action}], tun, tunStack, strictRoute, mtu, lan,
    activeIdx (для multi-server selector)."""
    settings = settings or {}
    try:
        port = int(settings.get("portMixed") or mixed_port)
    except (TypeError, ValueError):
        port = mixed_port

    outbounds = [{"type": "direct", "tag": "direct"}]
    endpoints: list = []

    # нормализуем: dict -> [dict], None -> []
    server_list = server if isinstance(server, list) else ([server] if server else [])

    if len(server_list) == 1:
        # одиночный сервер — теги как раньше ('proxy'), без селектора. Обратная совместимость.
        ob, ep = _build_server_member(server_list[0], PROXY_TAG, settings)
        if ob:
            outbounds.insert(0, ob)
        if ep:
            endpoints.append(ep)
        outbounds.extend(native_profiles.build_chain(server_list[0], PROXY_TAG))
    elif len(server_list) >= 2:
        # multi-server: каждому свой тег + selector-outbound 'proxy' над ними
        member_tags: list = []
        for i, s in enumerate(server_list):
            tag = server_tag(i)
            ob, ep = _build_server_member(s, tag, settings)
            if ob:
                outbounds.append(ob)
            if ep:
                endpoints.append(ep)
            outbounds.extend(native_profiles.build_chain(s, tag))
            member_tags.append(tag)
        try:
            active_idx = int(settings.get("activeIdx", 0) or 0)
        except (TypeError, ValueError):
            active_idx = 0
        active_idx = max(0, min(active_idx, len(member_tags) - 1))
        # Auto-failover (urltest) vs ручной selector. Urltest периодически тестит каждый
        # сервер на URL-delay и переключается автоматически — полезно если сервера падают.
        if settings.get("autoFailover"):
            outbounds.append({
                "type": "urltest",
                "tag": PROXY_TAG,
                "outbounds": member_tags,
                "url": "https://www.gstatic.com/generate_204",   # cheap 204 endpoint
                "interval": "3m",
                "tolerance": 50,        # ms: переключаемся только если новый сервер на 50ms быстрее
                "idle_timeout": "30m",  # бездействующие тесты тормозим
            })
        else:
            outbounds.append({
                "type": "selector",
                "tag": PROXY_TAG,
                "outbounds": member_tags,
                "default": member_tags[active_idx],
            })

    # listen: 0.0.0.0 разрешает подключения к нашему mixed-прокси из LAN; 127.0.0.1 — только локально
    listen_addr = "0.0.0.0" if settings.get("lan") else "127.0.0.1"
    inbounds = [{"type": "mixed", "listen": listen_addr, "listen_port": port}]
    route = _route_block(server, settings)
    if settings.get("tun"):
        inbounds.append(_tun_inbound(settings))
        # чтобы трафик до сервера и direct-узлов уходил через реальный интерфейс, а не в туннель
        route["auto_detect_interface"] = True

    cfg = {
        "log": {"level": "warn"},
        "dns": _dns_block(server, settings),
        "inbounds": inbounds,
        "outbounds": outbounds,
        "route": route,
    }
    if endpoints:
        cfg["endpoints"] = endpoints
    return cfg

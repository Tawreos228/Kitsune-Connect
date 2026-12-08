"""Parse routing and proxy settings from sing-box and Clash files."""

import json
import re


# ---- импорт правил маршрутизации из чужих клиентов ----
_CLASH_TYPE_MAP = {
    "DOMAIN":            "domain",
    "DOMAIN-SUFFIX":     "domain",       # значение запишем с '*.' впереди — наш _user_rule даст domain_suffix
    "IP-CIDR":           "ip",
    "IP-CIDR6":          "ip",
    "GEOIP":             "geoip",
    "GEOSITE":           "geosite",
    "PROCESS-NAME":      "process",
    "DST-PORT":          "port",
}
_CLASH_ACTION_MAP = {
    "DIRECT": "direct", "Direct": "direct", "direct": "direct",
    "REJECT": "block",  "Reject": "block",  "reject": "block",
    "REJECT-DROP": "block",
}


def _action_from_singbox(r: dict) -> str:
    """Маппинг sing-box rule → наш action (proxy/direct/block)."""
    if r.get("action") == "reject":
        return "block"
    ob = (r.get("outbound") or "").lower()
    if ob == "direct":
        return "direct"
    return "proxy"


def parse_singbox_rules(text: str) -> list[dict]:
    """sing-box JSON → наш формат. Принимает полный конфиг, объект с route.rules,
    объект с просто rules, или массив правил."""
    try:
        data = json.loads(text)
    except Exception:
        return []
    rules = data
    if isinstance(data, dict):
        if isinstance(data.get("route"), dict) and isinstance(data["route"].get("rules"), list):
            rules = data["route"]["rules"]
        elif isinstance(data.get("rules"), list):
            rules = data["rules"]
        else:
            return []
    if not isinstance(rules, list):
        return []
    out: list[dict] = []
    skip_actions = ("sniff", "hijack-dns", "resolve", "route-options")
    for r in rules:
        if not isinstance(r, dict):
            continue
        act_kind = r.get("action") or "route"
        if act_kind in skip_actions:
            continue
        # пропускаем системные правила: ip_is_private (LAN), protocol:dns
        if r.get("ip_is_private") or r.get("protocol") == "dns":
            continue
        action = _action_from_singbox(r)

        def push(typ: str, vals):
            if isinstance(vals, list):
                for v in vals:
                    out.append({"type": typ, "value": str(v), "action": action})
            elif vals is not None:
                out.append({"type": typ, "value": str(vals), "action": action})

        if "domain_suffix" in r:
            ds = r["domain_suffix"]
            for v in (ds if isinstance(ds, list) else [ds]):
                vs = str(v)
                # унифицируем под '*.' для UI
                if vs.startswith("."):
                    vs = "*" + vs
                out.append({"type": "domain", "value": vs, "action": action})
        if "domain" in r:
            push("domain", r["domain"])
        if "rule_set" in r:
            rs = r["rule_set"] if isinstance(r["rule_set"], list) else [r["rule_set"]]
            for tag in rs:
                t = str(tag)
                if t.startswith("geosite-"):
                    out.append({"type": "geosite", "value": t[len("geosite-"):], "action": action})
                elif t.startswith("geoip-"):
                    out.append({"type": "geoip", "value": t[len("geoip-"):], "action": action})
        if "ip_cidr" in r:
            push("ip", r["ip_cidr"])
        if "process_name" in r:
            push("process", r["process_name"])
        if "port" in r:
            push("port", r["port"])
    return out


def parse_clash_rules(text: str) -> list[dict]:
    """Clash/clash.meta YAML → наш формат. Минимальный парсер секции `rules:` без зависимости от PyYAML.
    Понимает форматы `- TYPE,VALUE,POLICY[,no-resolve]` (отступы + дефис)."""
    if not text:
        return []
    lines = text.splitlines()
    out: list[dict] = []
    in_block = False
    base_indent = -1
    for raw in lines:
        # ищем заголовок rules:
        if not in_block:
            if re.match(r"^\s*rules\s*:\s*(#.*)?$", raw):
                in_block = True
                base_indent = -1
                continue
            continue
        # внутри блока: пустые строки игнорим, выход — следующий top-level ключ
        if raw.strip() == "" or raw.lstrip().startswith("#"):
            continue
        m = re.match(r"^(\s*)-\s*(.+?)\s*$", raw)
        if not m:
            # не list-item → блок закончился
            in_block = False
            continue
        indent = len(m.group(1))
        if base_indent < 0:
            base_indent = indent
        elif indent < base_indent:
            in_block = False
            continue
        item = m.group(2)
        # снимаем кавычки если есть
        if (item.startswith('"') and item.endswith('"')) or (item.startswith("'") and item.endswith("'")):
            item = item[1:-1]
        parts = [p.strip() for p in item.split(",")]
        if len(parts) < 2:
            continue
        ctype = parts[0].upper()
        if ctype == "MATCH":               # финальный catch-all — пропускаем
            continue
        if ctype not in _CLASH_TYPE_MAP:    # неподдержанный (KEYWORD/SRC-PORT/...) — пропускаем
            continue
        ours_type = _CLASH_TYPE_MAP[ctype]
        cval = parts[1]
        policy = parts[2] if len(parts) >= 3 else "Proxy"
        action = _CLASH_ACTION_MAP.get(policy, "proxy")
        # нормализация значений
        if ctype == "DOMAIN-SUFFIX":
            cval = ("*." + cval) if not cval.startswith(("*.", ".")) else cval
        elif ctype in ("GEOIP", "GEOSITE"):
            cval = cval.lower()
        out.append({"type": ours_type, "value": cval, "action": action})
    return out


def _clash_alpn(v) -> list[str] | None:
    """Mihomo alpn: list или comma-string → list[str] или None."""
    if isinstance(v, list):
        out = [str(x).strip() for x in v if x is not None]
        return [x for x in out if x] or None
    if isinstance(v, str):
        out = [a.strip() for a in v.split(",") if a.strip()]
        return out or None
    return None


def _clash_network(p: dict) -> str:
    """Keep the supplied transport so the generator can reject unsupported ones."""
    return str(p.get("network") or "tcp").lower()


def _clash_proxy_to_kitsune(p: dict) -> dict | None:
    """Translate a supported Mihomo profile into Kitsune's fields."""
    if not isinstance(p, dict):
        return None
    t = (p.get("type") or "").lower()
    addr = str(p.get("server") or "").strip()
    try:
        port = int(p.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    name = str(p.get("name") or "").strip()
    if not addr:
        return None

    # WireGuard может прятать сервер в peers[0]; обработаем ниже
    if t != "wireguard" and port <= 0:
        return None

    base = {"name": name or addr, "address": addr, "port": port}

    if t in ("anytls", "naive", "socks5", "http"):
        return {**base, "protocol": "socks" if t == "socks5" else t,
                "username": str(p.get("username") or ""), "password": str(p.get("password") or ""),
                "tls": t in ("anytls", "naive") or (t == "http" and bool(p.get("tls"))),
                "sni": str(p.get("sni") or p.get("servername") or ""), "quic": bool(p.get("quic")),
                "insecure": bool(p.get("skip-cert-verify"))}

    if t == "vless":
        d = {**base, "protocol": "vless",
             "uuid": str(p.get("uuid") or ""),
             "flow": str(p.get("flow") or ""),
             "tls": bool(p.get("tls")),
             "sni": str(p.get("servername") or ""),
             "fp": str(p.get("client-fingerprint") or p.get("fingerprint") or ""),
             "transport": _clash_network(p)}
        if p.get("encryption"):
            d["encryption"] = str(p["encryption"])
        if d["transport"] in ("xhttp", "splithttp") and isinstance(p.get("xhttp-opts"), dict):
            options = p["xhttp-opts"]
            d.update(path=str(options.get("path") or ""), host=str(options.get("host") or ""),
                     xhttpMode=str(options.get("mode") or "auto"))
            if isinstance(options.get("extra"), dict):
                d["xhttpExtra"] = options["extra"]
        alpn = _clash_alpn(p.get("alpn"))
        if alpn:
            d["alpn"] = ",".join(alpn)
        r = p.get("reality-opts") or {}
        if isinstance(r, dict):
            if r.get("public-key"): d["pbk"] = str(r["public-key"])
            if r.get("short-id"):   d["sid"] = str(r["short-id"])
        ws = p.get("ws-opts") or {}
        if isinstance(ws, dict):
            if ws.get("path"): d["path"] = str(ws["path"])
            headers = ws.get("headers") or {}
            if isinstance(headers, dict):
                h = headers.get("Host") or headers.get("host")
                if h: d["host"] = str(h)
        grpc = p.get("grpc-opts") or {}
        if isinstance(grpc, dict) and grpc.get("grpc-service-name"):
            d["serviceName"] = str(grpc["grpc-service-name"])
        h2 = p.get("h2-opts") or {}
        if isinstance(h2, dict):
            if h2.get("path"): d["path"] = str(h2["path"])
            hosts = h2.get("host") or []
            if isinstance(hosts, list) and hosts:
                d["host"] = str(hosts[0])
        if p.get("skip-cert-verify"):
            d["insecure"] = True
        return d

    if t == "vmess":
        d = {**base, "protocol": "vmess",
             "uuid": str(p.get("uuid") or ""),
             "alterId": int(p.get("alterId") or 0),
             "vmessSecurity": str(p.get("cipher") or "auto"),
             "tls": bool(p.get("tls")),
             "sni": str(p.get("servername") or ""),
             "fp": str(p.get("client-fingerprint") or ""),
             "transport": _clash_network(p)}
        alpn = _clash_alpn(p.get("alpn"))
        if alpn:
            d["alpn"] = ",".join(alpn)
        ws = p.get("ws-opts") or {}
        if isinstance(ws, dict):
            if ws.get("path"): d["path"] = str(ws["path"])
            headers = ws.get("headers") or {}
            if isinstance(headers, dict):
                h = headers.get("Host") or headers.get("host")
                if h: d["host"] = str(h)
        grpc = p.get("grpc-opts") or {}
        if isinstance(grpc, dict) and grpc.get("grpc-service-name"):
            d["serviceName"] = str(grpc["grpc-service-name"])
        h2 = p.get("h2-opts") or {}
        if isinstance(h2, dict):
            if h2.get("path"): d["path"] = str(h2["path"])
            hosts = h2.get("host") or []
            if isinstance(hosts, list) and hosts:
                d["host"] = str(hosts[0])
        return d

    if t == "trojan":
        d = {**base, "protocol": "trojan",
             "password": str(p.get("password") or ""),
             "sni": str(p.get("sni") or ""),
             "tls": True,
             "fp": str(p.get("client-fingerprint") or p.get("fingerprint") or ""),
             "transport": _clash_network(p)}
        alpn = _clash_alpn(p.get("alpn"))
        if alpn:
            d["alpn"] = ",".join(alpn)
        ws = p.get("ws-opts") or {}
        if isinstance(ws, dict):
            if ws.get("path"): d["path"] = str(ws["path"])
            headers = ws.get("headers") or {}
            if isinstance(headers, dict):
                h = headers.get("Host") or headers.get("host")
                if h: d["host"] = str(h)
        grpc = p.get("grpc-opts") or {}
        if isinstance(grpc, dict) and grpc.get("grpc-service-name"):
            d["serviceName"] = str(grpc["grpc-service-name"])
        r = p.get("reality-opts") or {}
        if isinstance(r, dict):
            if r.get("public-key"): d["pbk"] = str(r["public-key"])
            if r.get("short-id"):   d["sid"] = str(r["short-id"])
        if p.get("skip-cert-verify"):
            d["insecure"] = True
        return d

    if t in ("ss", "shadowsocks"):
        d = {**base, "protocol": "shadowsocks",
             "method": str(p.get("cipher") or "aes-256-gcm"),
             "password": str(p.get("password") or "")}
        plugin = (p.get("plugin") or "").lower()
        po = p.get("plugin-opts") or {}
        if not isinstance(po, dict):
            po = {}
        if plugin == "obfs":
            d["ssPlugin"] = "obfs-local"
            mode = po.get("mode") or "tls"
            opts = [f"obfs={mode}"]
            if po.get("host"): opts.append(f"obfs-host={po['host']}")
            d["ssPluginOpts"] = ";".join(opts)
        elif plugin == "v2ray-plugin":
            d["ssPlugin"] = "v2ray-plugin"
            opts = [f"mode={po.get('mode') or 'websocket'}",
                    f"path={po.get('path') or '/'}"]
            if po.get("host"): opts.append(f"host={po['host']}")
            if po.get("tls"):  opts.append("tls")
            d["ssPluginOpts"] = ";".join(opts)
        elif plugin == "shadow-tls":
            # shadow-tls в sing-box не plugin, а отдельный shadowtls outbound с detour-pair'ом.
            # Полноценная поддержка требует генерации двух outbound'ов (shadowtls→shadowsocks)
            # и не вписывается в наш одно-outbound профиль. Пропускаем сервер.
            return None
        elif plugin:
            # kcptun / gost-plugin / restls — sing-box не маппит; пропускаем сервер
            return None
        return d

    if t == "hysteria2":
        d = {**base, "protocol": "hysteria2",
             "password": str(p.get("password") or ""),
             "sni": str(p.get("sni") or ""),
             "tls": True}
        alpn = _clash_alpn(p.get("alpn"))
        if alpn:
            d["alpn"] = ",".join(alpn)
        ports = p.get("ports")
        if isinstance(ports, str) and ports.strip():
            # mihomo формат: "443,8443,1000-2000" — sing-box server_ports принимает
            # list of strings, каждая строка = одиночный порт ИЛИ диапазон "start:end".
            # Разбиваем по запятой; "a-b" нормализуем в "a:b" (sing-box принимает ':').
            items = []
            for chunk in ports.split(","):
                c = chunk.strip()
                if not c: continue
                if "-" in c and not c.startswith("-"):
                    a, _, b = c.partition("-")
                    items.append(f"{a.strip()}:{b.strip()}")
                else:
                    # одиночный порт sing-box ждёт как "p:p"
                    items.append(f"{c}:{c}")
            if items:
                d["ports"] = items
        if p.get("obfs"):           d["obfsType"]     = str(p["obfs"])
        if p.get("obfs-password"):  d["obfsPassword"] = str(p["obfs-password"])
        for src, dst in (("up", "upMbps"), ("down", "downMbps")):
            v = p.get(src)
            if v is not None:
                try: d[dst] = int(float(str(v).split()[0]))
                except (TypeError, ValueError): pass
        if p.get("skip-cert-verify"):
            d["insecure"] = True
        return d

    if t == "tuic":
        d = {**base, "protocol": "tuic",
             "uuid": str(p.get("uuid") or ""),
             "password": str(p.get("password") or ""),
             "sni": str(p.get("sni") or ""),
             "tls": True}
        if p.get("congestion-controller"): d["congestion"]   = str(p["congestion-controller"])
        if p.get("udp-relay-mode"):        d["udpRelayMode"] = str(p["udp-relay-mode"])
        if p.get("reduce-rtt"):            d["zeroRtt"]      = True
        if p.get("disable-sni"):           d["disableSni"]   = True
        alpn = _clash_alpn(p.get("alpn"))
        if alpn:
            d["alpn"] = ",".join(alpn)
        if p.get("skip-cert-verify"):
            d["insecure"] = True
        return d

    if t == "wireguard":
        peers = p.get("peers") if isinstance(p.get("peers"), list) else []
        if peers:
            peer = peers[0]
            paddr = str(peer.get("server") or addr).strip()
            try:
                pport = int(peer.get("port") or port or 0)
            except (TypeError, ValueError):
                pport = port
        else:
            # legacy single-peer форма (поля прямо в proxy)
            peer = p
            paddr = addr
            pport = port
        if not paddr or pport <= 0 or not peer.get("public-key"):
            return None
        d = {"name": name or paddr, "address": paddr, "port": pport,
             "protocol": "wireguard",
             "wgKey":   str(p.get("private-key") or ""),
             "peerKey": str(peer.get("public-key") or ""),
             "psk":     str(peer.get("pre-shared-key") or ""),
             "localAddr": str(p.get("ip") or "")}
        if p.get("mtu"):
            try: d["mtu"] = int(p["mtu"])
            except (TypeError, ValueError): pass
        allowed = peer.get("allowed-ips")
        if isinstance(allowed, list):
            d["allowedIps"] = [str(a) for a in allowed if a]
        elif isinstance(allowed, str):
            d["allowedIps"] = [a.strip() for a in allowed.split(",") if a.strip()]
        return d

    # ssr / snell / socks5 / http / vmess-aead-variants — пропускаем
    return None


def parse_clash_proxies(text: str) -> list[dict]:
    """Mihomo/Clash YAML с секцией `proxies:` → список наших server-dict'ов.
    Использует PyYAML. Если он недоступен — пустой список (graceful degrade).
    Неподдержанные типы тихо пропускаются."""
    try:
        import yaml
    except ImportError:
        return []
    try:
        cfg = yaml.safe_load(text)
    except Exception:
        return []
    if not isinstance(cfg, dict):
        return []
    proxies = cfg.get("proxies")
    if not isinstance(proxies, list):
        return []
    out: list[dict] = []
    for p in proxies:
        d = _clash_proxy_to_kitsune(p)
        if d:
            out.append(d)
    return out


def parse_imported_rules(text: str) -> dict:
    """Авто-детект формата → парсинг. Возвращает {format, rules, count}.
    format ∈ {'singbox', 'clash', 'unknown'}."""
    if not text or not text.strip():
        return {"format": "unknown", "rules": [], "count": 0}
    stripped = text.lstrip()
    if stripped[:1] in ("{", "["):
        rules = parse_singbox_rules(text)
        return {"format": "singbox", "rules": rules, "count": len(rules)}
    if re.search(r"^\s*rules\s*:", text, flags=re.MULTILINE):
        rules = parse_clash_rules(text)
        return {"format": "clash", "rules": rules, "count": len(rules)}
    return {"format": "unknown", "rules": [], "count": 0}

"""Build, match, import, and share VPN profiles."""

import base64
import json
import re
from collections import defaultdict, deque
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse
from uuid import uuid4

from . import external_clients, masque_profiles


PROFILE_KEYS = ["protocol", "address", "port", "uuid", "password", "method",
                 "tls", "sni", "reality", "pbk", "sid", "spx", "transport", "path",
                 "host", "serviceName", "wgKey", "flow", "name", "encryption", "fp",
                 "alpn", "grpcMode", "xhttpMode", "xhttpExtra", "username", "socksVersion", "quic",
                 "nativeSection", "nativeOptions", "nativeChain", "openvpnAskCredentials",
                 "masqueSettings", "masqueTLS", "masqueRemoteDNS",
                 "externalOptions",
                 # VMess-extra:
                 "vmessSecurity", "alterId",
                 # WireGuard-only:
                 "peerKey", "localAddr", "allowedIps", "mtu", "psk",
                 # TUIC-only:
                 "congestion", "udpRelayMode", "zeroRtt", "insecure", "disableSni",
                 # Hysteria 2-only:
                 "obfsType", "obfsPassword", "upMbps", "downMbps", "ports", "pinSHA256",
                 # Shadowsocks plugin (из clash-yaml подписок):
                 "ssPlugin", "ssPluginOpts",
                 # AmneziaWG 2.0 (для WG-серверов с DPI-обфускацией):
                 "jc", "jmin", "jmax",
                 "s0", "s1", "s2", "s3", "s4",
                 "h1", "h2", "h3", "h4",
                 "i1", "i2", "i3", "i4", "i5",
                 # DNS из .conf — для AWG-туннеля критичен (иначе DNS leak)
                 "wgDns",
                 # PersistentKeepalive для NAT-traversal
                 "keepAlive"]

# Regional Indicator Symbol pair (🇦-🇿) → ISO alpha-2 country code.
# Провайдеры часто кладут флаг в fragment (#🇻🇳 SGP | tg_...), extract'им отсюда.
_FLAG_RE = re.compile(r"[\U0001F1E6-\U0001F1FF]{2}")
# Двухбуквенный ISO-код внутри name (типа " DE ", "FIN"). Приоритет над эмодзи —
# провайдеры иногда путают флаг ↔ text (🇬🇪 emoji + "DE" text — брать DE).
_ISO_TEXT_RE = re.compile(r"(?<![A-Z])([A-Z]{2,3})(?![A-Z])")
# Alias'ы: устаревшие / бытовые коды → официальные ISO-3166-1 alpha-2.
# Расширяемо: если провайдер придумывает свои — просто добавляем сюда.
_ISO_ALIAS = {
    "UK": "GB",     # United Kingdom → GB
    "EL": "GR",     # Greece (устаревший)
    "USA": "US",
    "GER": "DE",    # часто пишут в маркетинге
    "FIN": "FI",    # Finland shorthand
    "SWE": "SE",    # Sweden
    "NED": "NL",    # Netherlands
    "SPA": "ES", "ESP": "ES",
    "POR": "PT",
    "GBR": "GB",
    "RUS": "RU",
    "JPN": "JP",
    "KOR": "KR",
}
_COUNTRY_NAMES = re.compile(r"\b(США|UNITED STATES)\b", re.IGNORECASE)

def _flag_to_iso(pair: str) -> str:
    """🇷🇺 → 'RU'. Каждый Regional Indicator (0x1F1E6..0x1F1FF) = буква A..Z."""
    try:
        return "".join(chr(ord(c) - 0x1F1E6 + ord("A")) for c in pair[:2])
    except Exception:
        return ""

def _iso_to_flag(iso: str) -> str:
    """'RU' → 🇷🇺. Пара Regional Indicator symbols."""
    iso = (iso or "").upper()
    if len(iso) != 2 or not iso.isalpha():
        return ""
    try:
        return "".join(chr(ord("A") + (ord(c) - ord("A")) + 0x1F1A5) for c in iso)
    except Exception:
        return ""

def _named_country(name: str) -> str:
    if _COUNTRY_NAMES.search(name):
        return "US"
    for token in _ISO_TEXT_RE.findall(name):
        candidate = _ISO_ALIAS.get(token, token)
        if len(candidate) == 2:
            return candidate
    pair = _FLAG_RE.search(name)
    return _flag_to_iso(pair.group(0)) if pair else ""


def restore_country_flag(server: dict) -> None:
    """Recover a missing flag on a saved profile from its original label."""
    if not server.get("flag"):
        code = _named_country(str(server.get("name") or server.get("country") or ""))
        if code:
            server.update(code=code, flag=_iso_to_flag(code))


def make_server(data: dict) -> dict:
    name = (data.get("name") or "").strip() or (data.get("address") or "Сервер")
    addr = data.get("address") or ""
    port = data.get("port") or ""
    city = addr + ((":" + str(port)) if port else "")
    # Приоритет определения кода страны:
    #   1) явный data["code"] (если парсер сам его знает)
    #   2) 2-3 буквенный uppercase ISO-код в name — приоритетнее эмодзи, т.к.
    #      провайдеры иногда путают флаг с текстом (🇬🇪 emoji + "DE" text)
    #   3) эмодзи регионального флага
    #   4) первые 2 буквы имени (fallback, flag не рисуем — только буквы)
    code = (data.get("code") or "").upper()
    code = _ISO_ALIAS.get(code, code) or _named_country(name)
    flag = _iso_to_flag(code) if re.fullmatch(r"[A-Z]{2}", code) else ""
    if not code:
        cleaned = re.sub(r"[^A-Za-z]", "", name)
        code = cleaned[:2].upper() if cleaned else "??"
    srv = {"id": uuid4().hex, "code": code, "flag": flag, "country": name, "city": city,
           "ping": 0}
    for k in PROFILE_KEYS:
        if k in data:
            srv[k] = data[k]
    return srv

def profile_key(s: dict) -> tuple:
    """Сетевые параметры профиля без имени и результатов измерений."""
    other = {key: s[key] for key in PROFILE_KEYS
             if key not in ("protocol", "address", "port", "name") and s.get(key) is not None}
    return (
        str(s.get("protocol") or "").lower(),
        str(s.get("address") or "").lower(),
        str(s.get("port") or ""),
        json.dumps(other, sort_keys=True, ensure_ascii=False),
    )

def reconcile_subscription_servers(old: list[dict], fresh: list[dict]) -> list[dict]:
    previous = defaultdict(deque)
    for server in old:
        previous[profile_key(server)].append(server)
    for server in fresh:
        matches = previous.get(profile_key(server))
        if matches:
            match = matches.popleft()
            for field in ("id", "ping", "fav", "speedMbps", "speedAt"):
                if field in match:
                    server[field] = match[field]
    return fresh

def parse_link(link: str) -> dict | None:
    link = (link or "").strip()
    try:
        scheme = link.split("://", 1)[0].lower()
        if scheme == "masque":
            return masque_profiles.parse_link(link)
        if scheme in ("mieru", "mierus", "juicity"):
            return external_clients.parse_link(link)
        proxy_schemes = {
            "anytls": ("anytls", 443), "naive+https": ("naive", 443), "naive+quic": ("naive", 443),
            "socks": ("socks", 1080), "socks5": ("socks", 1080), "socks4": ("socks", 1080),
            "socks4a": ("socks", 1080), "http": ("http", 80), "https": ("http", 443),
        }
        if scheme in proxy_schemes and "://" in link:
            uri = urlparse(link)
            # Ordinary HTTP URLs in pasted text may refer to a page or subscription.
            if not uri.hostname or (scheme in ("http", "https") and not uri.username
                                    and (not uri.port or uri.path not in ("", "/") or uri.query)):
                return None
            protocol, default_port = proxy_schemes[scheme]
            query = parse_qs(uri.query)
            user, password = unquote(uri.username or ""), unquote(uri.password or "")
            return {
                "protocol": protocol, "address": uri.hostname, "port": uri.port or default_port,
                "name": unquote(uri.fragment) or uri.hostname,
                "username": "" if protocol == "anytls" else user,
                "password": (password or user) if protocol == "anytls" else password,
                "tls": protocol in ("anytls", "naive") or scheme == "https",
                "sni": query.get("sni", [""])[0], "quic": scheme == "naive+quic",
                "socksVersion": {"socks4": "4", "socks4a": "4a"}.get(scheme, "5") if protocol == "socks" else "",
                "path": unquote(uri.path) if protocol == "http" and uri.path != "/" else "",
            }
        if link.startswith("vless://") or link.startswith("trojan://"):
            proto = "vless" if link.startswith("vless://") else "trojan"
            u = urlparse(link)
            q = parse_qs(u.query)

            def g(k, d=""):
                return q.get(k, [d])[0]

            alpn_raw = g("alpn", "")
            alpn_list = [a.strip() for a in alpn_raw.split(",") if a.strip()] if alpn_raw else []
            data = {
                "protocol": proto,
                "address": u.hostname or "",
                "port": u.port or 443,
                "name": unquote(u.fragment) if u.fragment else (u.hostname or ""),
            }
            if proto == "vless":
                data["uuid"] = u.username or ""
            else:
                data["password"] = unquote(u.username or "")    # пароли часто URL-encoded
            sec = g("security", "none")
            data["tls"] = sec in ("tls", "reality")
            data["reality"] = sec == "reality"
            data["sni"] = g("sni") or g("host")
            data["pbk"] = g("pbk")
            data["sid"] = g("sid")
            data["spx"] = unquote(g("spx", ""))                  # Reality spider-path
            data["flow"] = g("flow")
            data["encryption"] = g("encryption")
            data["fp"] = g("fp")
            if alpn_list: data["alpn"] = alpn_list
            t = g("type", "tcp")
            data["transport"] = t.lower()
            data["path"] = unquote(g("path", ""))
            data["host"] = g("host")
            data["serviceName"] = g("serviceName")
            # gRPC mode: gun (по умолчанию) / multi
            if g("mode"): data["grpcMode"] = g("mode")
            if data["transport"] in ("xhttp", "splithttp"):
                data["xhttpMode"] = g("mode") or "auto"
                if g("extra"):
                    extra = json.loads(g("extra"))
                    if not isinstance(extra, dict):
                        return None
                    data["xhttpExtra"] = extra
            return data
        if link.startswith("vmess://"):
            raw = link[8:]
            raw += "=" * (-len(raw) % 4)
            j = json.loads(base64.b64decode(raw).decode("utf-8", "ignore"))
            net = j.get("net", "tcp")
            alpn_raw = j.get("alpn", "")
            if isinstance(alpn_raw, list):
                alpn_list = [str(a).strip() for a in alpn_raw if str(a).strip()]
            else:
                alpn_list = [a.strip() for a in str(alpn_raw).split(",") if a.strip()]
            data = {
                "protocol": "vmess",
                "name": j.get("ps") or j.get("add", ""),
                "address": j.get("add", ""),
                "port": int(j.get("port", 443) or 443),
                "uuid": j.get("id", ""),
                "tls": j.get("tls", "") == "tls",
                "sni": j.get("sni", "") or j.get("host", ""),
                "transport": net.lower(),
                "path": j.get("path", ""),
                "host": j.get("host", ""),
            }
            # security/cipher: auto/aes-128-gcm/chacha20-poly1305/none/zero
            scy = j.get("scy") or j.get("security") or j.get("type")
            if scy and scy in ("auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"):
                data["vmessSecurity"] = scy
            # alterId (legacy MD5-AEAD): 0 = AEAD, >0 = legacy
            try:
                aid = int(j.get("aid") or 0)
                if aid > 0: data["alterId"] = aid
            except (TypeError, ValueError):
                pass
            if alpn_list: data["alpn"] = alpn_list
            if j.get("fp"): data["fp"] = j.get("fp")
            # gRPC mode (gun / multi) приходит в "type" поле — но переименовали скрипт
            if j.get("type") in ("gun", "multi") and net == "grpc":
                data["grpcMode"] = j.get("type")
            # serviceName для gRPC может прийти как "path"
            if net == "grpc" and not j.get("serviceName"):
                data["serviceName"] = j.get("path") or ""
            return data
        if link.startswith("tuic://"):
            # tuic://uuid:password@host:port?congestion_control=bbr&udp_relay_mode=native
            #     &alpn=h3,spdy/3.1&sni=...&allow_insecure=0&disable_sni=0#name
            u = urlparse(link)
            q = parse_qs(u.query)
            def g(k, d=""): return q.get(k, [d])[0]
            uid, pwd = (u.username or ""), ""
            if u.password is not None:
                pwd = u.password
            alpn_raw = g("alpn") or "h3"
            alpn_list = [a.strip() for a in alpn_raw.split(",") if a.strip()]
            data = {
                "protocol": "tuic",
                "name": unquote(u.fragment) if u.fragment else (u.hostname or ""),
                "address": u.hostname or "",
                "port": u.port or 443,
                "uuid": unquote(uid),
                "password": unquote(pwd),
                "tls": True,
                "sni": g("sni") or g("peer") or "",
                "alpn": alpn_list,                                 # обязательно для TUIC
                "congestion": g("congestion_control") or g("cc") or "bbr",
                "udpRelayMode": g("udp_relay_mode") or g("urm") or "native",
                "zeroRtt": g("zero_rtt") in ("1", "true", "yes"),
                "insecure": g("allow_insecure") in ("1", "true", "yes"),
                "disableSni": g("disable_sni") in ("1", "true", "yes"),
            }
            return data
        if link.startswith("hy2://") or link.startswith("hysteria2://"):
            # hy2://password@host:port[,port2,p3-p4]?sni=...&obfs=salamander&obfs-password=xxx
            #      &insecure=0&pinSHA256=…&upmbps=…&downmbps=…#name
            # urlparse не справляется с запятыми/диапазонами в port — извлекаем netloc вручную.
            scheme_sep = link.index("://") + 3
            rest = link[scheme_sep:]
            frag = ""
            if "#" in rest:
                rest, frag = rest.split("#", 1)
            query = ""
            if "?" in rest:
                rest, query = rest.split("?", 1)
            # rest сейчас: [userinfo@]host[:portspec][/...]
            if "/" in rest:
                rest = rest.split("/", 1)[0]
            pwd = ""
            if "@" in rest:
                cred, hostpart = rest.rsplit("@", 1)
                pwd = cred
            else:
                hostpart = rest
            # hostpart может содержать ':' для портов; если есть запятая/дефис — это port hopping
            host = hostpart
            port_single = 443
            ports_spec = ""
            if ":" in hostpart:
                host, port_raw = hostpart.rsplit(":", 1)
                if "," in port_raw or "-" in port_raw:
                    ports_spec = port_raw
                    # для single-port берём первый из списка как fallback
                    first = port_raw.replace("-", ",").split(",", 1)[0]
                    try: port_single = int(first)
                    except ValueError: port_single = 443
                else:
                    try: port_single = int(port_raw)
                    except ValueError: port_single = 443
            q = parse_qs(query)
            def g(k, d=""): return q.get(k, [d])[0]
            obfs_t = g("obfs") or ""
            obfs_pwd = g("obfs-password") or g("obfs_password") or ""
            data = {
                "protocol": "hysteria2",
                "name": unquote(frag) if frag else host,
                "address": host,
                "port": port_single,
                "password": unquote(pwd),
                "tls": True,
                "sni": g("sni") or g("peer") or "",
                "insecure": g("insecure") in ("1", "true", "yes"),
            }
            if ports_spec:
                # Sing-box ожидает "2080:3000" (двоеточие), приводим из hysteria-стиля
                # "1080,5000-6000" → ["1080:1080", "5000:6000"]
                pieces = []
                for chunk in ports_spec.split(","):
                    chunk = chunk.strip()
                    if "-" in chunk:
                        a, _, b = chunk.partition("-")
                        pieces.append(f"{a.strip()}:{b.strip()}")
                    elif chunk:
                        pieces.append(f"{chunk}:{chunk}")
                if pieces:
                    data["ports"] = pieces
            if obfs_t and obfs_pwd:
                data["obfsType"] = obfs_t
                data["obfsPassword"] = unquote(obfs_pwd)
            if g("pinSHA256"): data["pinSHA256"] = g("pinSHA256")
            if g("upmbps"): data["upMbps"] = g("upmbps")
            if g("downmbps"): data["downMbps"] = g("downmbps")
            return data
        if link.startswith("ss://"):
            rest = link[5:]
            name = ""
            if "#" in rest:
                rest, frag = rest.split("#", 1)
                name = unquote(frag)
            host, port, method, password = "", 443, "aes-256-gcm", ""
            if "@" in rest:
                creds, hostport = rest.split("@", 1)
                try:
                    dec = base64.urlsafe_b64decode(creds + "=" * (-len(creds) % 4)).decode("utf-8", "ignore")
                except Exception:
                    dec = creds
                if ":" in dec:
                    method, password = dec.split(":", 1)
                hostport = hostport.split("?", 1)[0]
                if ":" in hostport:
                    host, p = hostport.rsplit(":", 1)
                    port = int(p) if p.isdigit() else 443
                else:
                    host = hostport
            else:
                dec = base64.urlsafe_b64decode(rest + "=" * (-len(rest) % 4)).decode("utf-8", "ignore")
                if "@" in dec:
                    mp, hp = dec.split("@", 1)
                    if ":" in mp:
                        method, password = mp.split(":", 1)
                    if ":" in hp:
                        host, p = hp.rsplit(":", 1)
                        port = int(p) if p.isdigit() else 443
            return {"protocol": "shadowsocks", "name": name or host, "address": host,
                    "port": port, "password": password, "method": method, "tls": False}
    except Exception:
        return None
    return None


def server_link(s: dict) -> str:
    if s.get("nativeOptions") or s.get("protocol") == "ikev2":
        return ""
    proto = s.get("protocol", "vless")
    if proto == "masque":
        return masque_profiles.server_link(s)
    if external_clients.requires_external(s):
        return external_clients.share_link(s)
    addr = s.get("address") or "host"
    port = s.get("port") or 443
    name = s.get("country") or s.get("name") or ""
    frag = "#" + quote(str(name)) if name else ""
    if proto in ("anytls", "naive", "socks", "http"):
        scheme = {
            "anytls": "anytls", "naive": "naive+quic" if s.get("quic") else "naive+https",
            "socks": "socks" + (s.get("socksVersion") or "5"),
            "http": "https" if s.get("tls") else "http",
        }[proto]
        host = f"[{addr}]" if ":" in addr and not addr.startswith("[") else addr
        username, password = s.get("username") or "", s.get("password") or ""
        creds = quote(password, safe="") + "@" if proto == "anytls" else (
            quote(username, safe="") + ":" + quote(password, safe="") + "@" if username or password else "")
        query = "?" + urlencode({"sni": s["sni"]}) if s.get("sni") else ""
        path = quote(s.get("path") or "", safe="/") if proto == "http" else ""
        return f"{scheme}://{creds}{host}:{port}{path}{query}{frag}"
    if proto in ("vless", "trojan"):
        params = ["security=" + ("reality" if s.get("reality") else ("tls" if s.get("tls", True) else "none"))]
        if s.get("sni"):
            params.append("sni=" + s["sni"])
        if proto == "vless" and s.get("flow"):
            params.append("flow=" + s["flow"])
        if s.get("reality"):
            if s.get("pbk"):
                params.append("pbk=" + s["pbk"])
            if s.get("sid"):
                params.append("sid=" + s["sid"])
        params.append("type=" + s.get("transport", "tcp"))
        if s.get("path"):
            params.append("path=" + quote(s["path"], safe=""))
        if s.get("host"):
            params.append("host=" + s["host"])
        if s.get("serviceName"):
            params.append("serviceName=" + s["serviceName"])
        if s.get("encryption") and s["encryption"] != "none":
            params.append("encryption=" + quote(s["encryption"], safe=""))
        if s.get("xhttpMode"):
            params.append("mode=" + quote(s["xhttpMode"], safe=""))
        if s.get("xhttpExtra"):
            params.append("extra=" + quote(json.dumps(s["xhttpExtra"], separators=(",", ":")), safe=""))
        cred = s.get("uuid") if proto == "vless" else s.get("password")
        return f"{proto}://{cred or ''}@{addr}:{port}?{'&'.join(params)}{frag}"
    if proto == "vmess":
        j = {"v": "2", "ps": name, "add": addr, "port": str(port), "id": s.get("uuid", ""),
             "aid": "0", "net": s.get("transport", "tcp"), "type": "none",
             "host": s.get("host", ""), "path": s.get("path", ""),
             "tls": "tls" if s.get("tls", True) else "", "sni": s.get("sni", "")}
        return "vmess://" + base64.b64encode(json.dumps(j).encode()).decode()
    if proto == "shadowsocks":
        creds = base64.urlsafe_b64encode(
            f"{s.get('method', 'aes-256-gcm')}:{s.get('password', '')}".encode()).decode().rstrip("=")
        return f"ss://{creds}@{addr}:{port}{frag}"
    return f"{proto}://{addr}:{port}{frag}"

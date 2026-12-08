"""Download subscription payloads and decode their metadata."""

import base64
import json
import re
import ssl
import urllib.parse
import urllib.request


def fetch_subscription(url: str, timeout: float = 15.0,
                       hwid: str = "") -> tuple[str, dict] | tuple[None, dict]:
    """Загрузка тела подписки по URL. Возвращает (body, headers) — headers — это плоский dict
    с lower-case ключами (caller'у удобнее читать Profile-Update-Interval / Subscription-Userinfo).
    При ошибке: (None, {}).

    hwid: opt UUID устройства. Провайдеры типа notaVPN шлют 403 без него ({"detail":"HWID header
    required"}). Многие принимают любой валидный UUID; строгие whitelist'ят конкретные (тогда
    юзер должен вручную задать HWID из своего Happ/etc в Settings).

    HTTPS проверяет сертификат и имя сервера средствами системного хранилища доверия.
    Используем CookieJar — многие subscription-сервисы делают cookie-based gating
    (302 + Set-Cookie на первом запросе, реальный контент только с куки)."""
    if not url:
        return None, {}
    try:
        import http.cookiejar

        class SubscriptionRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                target_scheme = urllib.parse.urlsplit(newurl).scheme
                if target_scheme == "https" or (req.type == "http" and target_scheme == "http"):
                    return super().redirect_request(req, fp, code, msg, headers, newurl)
                return None

        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            return None, {}
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cj),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()),
            SubscriptionRedirect(),
        )
        # ВАЖНО: строгие панели (notaVPN, Marzban, Marzneshin) режут запросы без
        # Sec-Fetch-* / Accept-Language / чуть-чуть больше похожего на браузер — отдают
        # 403 на голый UA "Kitsune/1.0". Симулируем навигацию Chrome.
        headers_out = {
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"),
            "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                        "image/avif,image/webp,image/apng,*/*;q=0.8"),
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }
        if hwid:
            headers_out["HWID"] = hwid

        def _get(u: str) -> tuple[str, dict]:
            req = urllib.request.Request(u, headers=headers_out)
            with opener.open(req, timeout=timeout) as r:
                body_ = r.read().decode("utf-8", "ignore")
                headers_ = {k.lower(): v for k, v in (r.headers.items() or [])}
                return body_, headers_

        # Первая попытка.
        try:
            body, headers = _get(url)
        except urllib.error.HTTPError as e:
            # Landing 403 → пробуем /raw (Marzban/Marzneshin/notaVPN отдают JSON там).
            if e.code == 403 and not url.rstrip("/").endswith("/raw"):
                body, headers = _get(url.rstrip("/") + "/raw")
            else:
                raise

        # Если body — HTML/JSON лендинг (Marzban), попробуем достать URIs через /raw.
        # Признак: нет vless/vmess/trojan/ss/hy2/tuic:// в теле, но есть <html> или {"body":.
        looks_like_landing = (
            "://" not in body[:200] and
            ("<html" in body[:500].lower() or body.lstrip().startswith("{"))
        )
        if looks_like_landing and not url.rstrip("/").endswith("/raw"):
            try:
                raw_body, raw_headers = _get(url.rstrip("/") + "/raw")
                # если /raw дал JSON с body.links[] — соберём в base64-list подписки
                jbody = raw_body.lstrip()
                if jbody.startswith("{"):
                    data = json.loads(raw_body)
                    links = (((data or {}).get("body") or {}).get("links") or [])
                    if isinstance(links, list) and links:
                        body = "\n".join(str(l) for l in links if l)
                        headers = raw_headers
            except Exception:
                pass    # /raw не сработал — отдаём то что было

        return body, headers
    except Exception:
        return None, {}


def parse_profile_update_interval(headers: dict) -> int:
    """Surge-style header Profile-Update-Interval: <hours>. Возвращает int часов (>0) или 0."""
    try:
        v = headers.get("profile-update-interval") if headers else None
        if not v:
            return 0
        # некоторые сервера присылают "24" или "24h" или "24 hours"
        s = str(v).strip().lower().rstrip("h").split()[0]
        h = int(float(s))
        return h if h > 0 else 0
    except Exception:
        return 0


def decode_subscription(text: str) -> list:
    """Тело подписки -> список ссылок. Поддержка base64-блоба и плейн-текста."""
    raw = (text or "").strip()
    content = raw
    try:
        dec = base64.b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", "ignore")
        if "://" in dec:
            content = dec
    except Exception:
        pass
    return [x for x in re.split(r"\s+", content) if "://" in x]

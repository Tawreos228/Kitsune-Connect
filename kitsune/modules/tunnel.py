"""sing-box runtime and shared entry points for the desktop VPN controller."""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from ..shared.paths import CORE_DIR as _CORE_DIR
from ..shared.paths import state_dir
from ..shared.windows_system import (
    ELEVATE_TASK_NAME,
    KS_RULE_NAME,
    _hidden_kwargs,
    firewall_block_all_outbound,
    firewall_unblock_all,
    has_elevate_task,
    is_admin,
    scan_apps_raw,
    uninstall_elevate_task,
)
from .amneziawg import (
    awg_available,
    awg_force_remove_tunnel,
    awg_iface_stats,
    awg_install_tunnel,
    awg_list_kitsune_tunnels,
    awg_peer_handshake,
    awg_tunnel_exit_ip,
    awg_tunnel_name,
    awg_tunnel_running,
    awg_uninstall_tunnel,
    gen_awg_conf,
    is_awg_profile,
)
from .config_imports import (
    parse_clash_proxies,
    parse_clash_rules,
    parse_imported_rules,
    parse_singbox_rules,
)
from .singbox_config import (
    MIXED_PORT,
    PROXY_TAG,
    _build_server_member,
    build_outbound,
    gen_config,
    parse_wireguard_conf,
    server_tag,
)
from .subscriptions import fetch_subscription, parse_profile_update_interval
from . import external_clients, xray_bridge

CLASH_HOST = "127.0.0.1"
_GH_SINGBOX_API = "https://api.github.com/repos/SagerNet/sing-box/releases/latest"
_GH_NEKORAY_API = "https://api.github.com/repos/MatsuriDayo/nekoray/releases/latest"
_GH_KITSUNE_API = "https://api.github.com/repos/Tawreos228/Kitsune-Connect/releases/latest"

# Версия приложения — синхронизировать с installer.iss MyAppVersion перед каждым релизом.
APP_VERSION = "0.6.0-rc.1"



def core_cmd() -> list[str]:
    """База команды ядра — официальный sing-box.exe (upstream SagerNet/sing-box).
    Раньше пытались использовать nekobox_core.exe (форк MatsuriDayo) для лишних протоколов
    типа Naive — но он расходился с тем что обновляет UI-кнопка «Update sing-box». Перешли
    на чистый upstream чтобы то-что-в-UI совпадало с тем-что-реально-запускается."""
    return [str(_CORE_DIR / "sing-box.exe")]


def check_config(cfg: dict, *, through_stdin: bool = False) -> tuple[bool, str]:
    """Валидация конфига встроенной проверкой sing-box."""
    with tempfile.TemporaryDirectory(prefix="kitsune-check-") as directory:
        serialized = json.dumps(cfg, ensure_ascii=False)
        path = "stdin"
        stdin = {"input": serialized} if through_stdin else {}
        if not through_stdin:
            config = Path(directory) / "config.json"
            config.write_text(serialized, encoding="utf-8")
            path = str(config)
        try:
            r = subprocess.run(core_cmd() + ["check", "-c", path],
                               capture_output=True, encoding="utf-8", errors="replace",
                               timeout=15, **stdin, **_hidden_kwargs())
        except subprocess.TimeoutExpired:
            return False, "sing-box check: истекло время проверки (15 с)"
    return r.returncode == 0, (r.stderr or r.stdout).strip()


# ---- автообновление ядра (sing-box.exe) ----
def core_version(exe: str | Path = "sing-box.exe") -> str | None:
    """Версия бинаря ядра, напр. 'v1.13.12'. None если бинарь отсутствует/не отвечает."""
    p = _CORE_DIR / exe
    if not p.exists():
        return None
    try:
        r = subprocess.run([str(p), "version"], capture_output=True, text=True,
                           timeout=5, **_hidden_kwargs())
        # официальный sing-box stdout: "sing-box version 1.13.12"
        if r.returncode != 0:
            return None
        m = re.search(r"sing-box version\s+v?(\d+\.\d+\.\d+[\w\.\-]*)", r.stdout or "")
        return ("v" + m.group(1)) if m else None
    except Exception:
        return None


_CORE_DOWNLOAD_LIMIT = 128 * 1024 * 1024
_INSTALLER_DOWNLOAD_LIMIT = 256 * 1024 * 1024
_RELEASE_DOWNLOAD_HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}


def newer_release(tag: str, installed: str) -> bool:
    """Only offer upgrades to stable releases."""
    candidate = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    current = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(-[\w.-]+)?", installed)
    if not candidate or not current:
        return False
    latest = tuple(map(int, candidate.groups()))
    previous = tuple(map(int, current.groups()[:3]))
    return latest > previous or (latest == previous and current.group(4) is not None)


def _github_latest(api_url: str) -> dict | None:
    try:
        req = urllib.request.Request(api_url, headers={
            "User-Agent": "Kitsune/1.0",
            "Accept": "application/vnd.github+json",
        })
        with urllib.request.urlopen(req, timeout=10) as r:
            if urllib.parse.urlsplit(r.geturl()).netloc != "api.github.com" or not r.geturl().startswith("https://"):
                return None
            limit = 2 * 1024 * 1024
            data = r.read(limit + 1)
            if len(data) <= limit:
                return json.loads(data)
    except Exception:
        return None


def _find_release_asset(data: dict, repo: str, name: str, max_size: int) -> dict | None:
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
        return None
    url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
    assets = data.get("assets")
    if not isinstance(assets, list):
        return None
    for asset in assets:
        if not isinstance(asset, dict) or asset.get("name") != name or asset.get("browser_download_url") != url:
            continue
        digest = asset.get("digest")
        size = asset.get("size")
        if isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            if type(size) is int and 0 < size <= max_size:
                return {"tag": tag, "name": name, "url": url, "sha256": digest[7:], "size": size}
    return None


def latest_singbox_release() -> dict | None:
    """Метаданные проверяемого архива SagerNet/sing-box для Windows AMD64."""
    data = _github_latest(_GH_SINGBOX_API)
    if not isinstance(data, dict):
        return None
    tag = data.get("tag_name")
    if not isinstance(tag, str):
        return None
    return _find_release_asset(data, "SagerNet/sing-box",
                               f"sing-box-{tag.removeprefix('v')}-windows-amd64.zip",
                               _CORE_DOWNLOAD_LIMIT)


def latest_nekoray_release() -> dict | None:
    """Метаданные последнего релиза MatsuriDayo/nekoray (для информации; авто-обновление не реализуем)."""
    data = _github_latest(_GH_NEKORAY_API)
    if not isinstance(data, dict):
        return None
    return {"tag": data.get("tag_name") or "",
            "url": data.get("html_url"),
            "name": data.get("name")}


def latest_kitsune_release() -> dict | None:
    """Метаданные проверяемого установщика последнего релиза Kitsune Connect."""
    data = _github_latest(_GH_KITSUNE_API)
    if not isinstance(data, dict):
        return None
    return _find_release_asset(data, "Tawreos228/Kitsune-Connect",
                               "KitsuneSetup.exe", _INSTALLER_DOWNLOAD_LIMIT)


def _allowed_release_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc in _RELEASE_DOWNLOAD_HOSTS


class _ReleaseRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed_release_url(newurl):
            raise ValueError("недопустимый адрес загрузки обновления")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _stream_download(asset: dict, dest: Path, max_size: int, on_progress=None) -> None:
    """Скачать ровно указанный в релизе объём и проверить SHA-256."""
    import hashlib

    url, expected_digest, expected_size = asset.get("url"), asset.get("sha256"), asset.get("size")
    if (not isinstance(url, str) or not _allowed_release_url(url)
            or not isinstance(expected_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_digest)
            or type(expected_size) is not int or not 0 < expected_size <= max_size):
        raise ValueError("неполные или недопустимые метаданные обновления")

    digest = hashlib.sha256()
    opener = urllib.request.build_opener(_ReleaseRedirectHandler())
    deadline = time.monotonic() + 180
    with opener.open(url, timeout=20) as response, dest.open("xb") as file:
        content_length = response.headers.get("Content-Length")
        if content_length is not None and int(content_length) != expected_size:
            raise ValueError("размер файла отличается от метаданных релиза")
        read = 0
        while chunk := response.read1(min(65536, expected_size - read + 1)):
            read += len(chunk)
            if read > expected_size:
                raise ValueError("размер файла превышает метаданные релиза")
            if time.monotonic() > deadline:
                raise TimeoutError("истекло время загрузки обновления")
            digest.update(chunk)
            file.write(chunk)
            if on_progress is not None:
                on_progress(read, expected_size)
    if read != expected_size or digest.hexdigest() != expected_digest:
        raise ValueError("размер или SHA-256 файла отличается от метаданных релиза")


def download_and_run_installer(asset: dict, on_progress=None) -> tuple[bool, str]:
    """Запустить установщик только после проверки размера и SHA-256."""
    import shutil

    directory = None
    try:
        directory = Path(tempfile.mkdtemp(prefix="Kitsune-update-"))
        dest = directory / "KitsuneSetup.exe"
        _stream_download(asset, dest, _INSTALLER_DOWNLOAD_LIMIT, on_progress)
        # Установщик использует этот путь после выхода текущего процесса.
        subprocess.Popen([str(dest), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                         cwd=directory)
    except Exception as e:
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)
        return False, str(e)[:160]
    return True, str(dest)


def install_core_update(asset: dict, on_progress=None) -> tuple[bool, str]:
    """Проверить скачанное ядро до атомарной замены рабочего бинарника."""
    import shutil
    import zipfile

    dest = _CORE_DIR / "sing-box.exe"
    try:
        with tempfile.TemporaryDirectory(prefix="update-", dir=_CORE_DIR, ignore_cleanup_errors=True) as directory:
            stage = Path(directory)
            archive = stage / "release.zip"
            _stream_download(asset, archive, _CORE_DOWNLOAD_LIMIT, on_progress)
            candidate = stage / dest.name
            cronet = stage / "libcronet.dll"
            with zipfile.ZipFile(archive) as release:
                members = [item for item in release.infolist()
                           if Path(item.filename).name == dest.name and not item.is_dir()]
                if len(members) != 1 or not 0 < members[0].file_size <= _CORE_DOWNLOAD_LIMIT:
                    return False, "в архиве нет единственного допустимого sing-box.exe"
                with release.open(members[0]) as source, candidate.open("xb") as output:
                    shutil.copyfileobj(source, output)
                libraries = [item for item in release.infolist()
                             if Path(item.filename).name == cronet.name and not item.is_dir()]
                if libraries:
                    if len(libraries) != 1 or not 0 < libraries[0].file_size <= _CORE_DOWNLOAD_LIMIT:
                        return False, "некорректная библиотека libcronet.dll в архиве"
                    with release.open(libraries[0]) as source, cronet.open("xb") as output:
                        shutil.copyfileobj(source, output)

            expected_version = "v" + asset["tag"].removeprefix("v")
            if core_version(candidate) != expected_version:
                return False, "версия скачанного ядра отличается от версии релиза"
            profile = {"protocol": "vless", "address": "192.0.2.1", "port": 443,
                       "uuid": "00000000-0000-4000-8000-000000000001"}
            config = stage / "check.json"
            config.write_text(json.dumps(gen_config(profile, {"tun": True})), encoding="utf-8")
            check = subprocess.run([str(candidate), "check", "-c", str(config)],
                                   capture_output=True, text=True, timeout=15, **_hidden_kwargs())
            if check.returncode != 0:
                return False, (check.stderr or "ядро отклонило тестовый конфиг").strip()[:160]

            installed_dll = _CORE_DIR / cronet.name
            backup = stage / "previous-libcronet.dll"
            if cronet.is_file():
                naive = {"protocol": "naive", "address": "192.0.2.1", "port": 443,
                         "username": "sample", "password": "sample"}
                config.write_text(json.dumps(gen_config(naive, {})), encoding="utf-8")
                check = subprocess.run([str(candidate), "check", "-c", str(config)],
                                       capture_output=True, text=True, timeout=15, **_hidden_kwargs())
                if check.returncode != 0:
                    return False, (check.stderr or "ядро отклонило конфигурацию NaiveProxy").strip()[:160]
                if installed_dll.is_file():
                    shutil.copy2(installed_dll, backup)
                os.replace(cronet, installed_dll)
            try:
                # The executable remains available until its same-volume replacement succeeds.
                os.replace(candidate, dest)
            except OSError:
                if libraries:
                    if backup.exists():
                        os.replace(backup, installed_dll)
                    else:
                        installed_dll.unlink(missing_ok=True)
                raise
        return True, expected_version
    except PermissionError:
        return False, "нет доступа на запись или файл занят"
    except Exception as e:
        return False, str(e)[:140]


def port_listening(port: int = MIXED_PORT, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


# ---- Clash API (статистика трафика и URL-delay) ----
def _free_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind((CLASH_HOST, 0))
        return sock.getsockname()[1]


class ClashControl:
    """Control endpoint for one sing-box process."""

    def __init__(self) -> None:
        self.address = f"{CLASH_HOST}:{_free_loopback_port()}"
        self.secret = secrets.token_urlsafe(32)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _request(self, path: str, timeout: float, body: bytes | None = None):
        req = urllib.request.Request(
            f"http://{self.address}{path}", data=body,
            method="PUT" if body is not None else "GET",
            headers={"Authorization": f"Bearer {self.secret}", "Content-Type": "application/json"},
        )
        try:
            with self._opener.open(req, timeout=timeout) as response:
                if body is not None:
                    return 200 <= response.status < 300
                return json.load(response)
        except (OSError, ValueError):
            return None

    def traffic(self) -> tuple[int, int] | None:
        data = self._request("/connections", 0.8)
        if isinstance(data, dict):
            down, up = data.get("downloadTotal"), data.get("uploadTotal")
            if isinstance(down, int) and isinstance(up, int):
                return down, up
        return None

    def delay(self, url: str = "https://www.gstatic.com/generate_204",
              timeout_ms: int = 4000, tag: str = PROXY_TAG) -> int | None:
        query = urllib.parse.urlencode({"timeout": timeout_ms, "url": url})
        path = f"/proxies/{urllib.parse.quote(tag, safe='')}/delay?{query}"
        data = self._request(path, timeout_ms / 1000 + 1)
        if isinstance(data, dict) and isinstance(data.get("delay"), int):
            return data["delay"]
        return None

    def selected(self) -> str:
        data = self._request(f"/proxies/{PROXY_TAG}", 0.8)
        return str(data.get("now") or "") if isinstance(data, dict) else ""

    def select(self, member_tag: str) -> bool:
        body = json.dumps({"name": member_tag}).encode("utf-8")
        return bool(self._request(f"/proxies/{PROXY_TAG}", 1.5, body))


def honest_ping_batch(servers: list[dict],
                      url: str = "https://www.gstatic.com/generate_204",
                      timeout_ms: int = 5000,
                      settle: float = 2.5) -> list[int | None]:
    """Честный HTTP-пинг всех серверов группы через ВРЕМЕННЫЙ sing-box процесс.

    Механика: собираем конфиг с urltest-outbound из всех серверов (тегируем srv-0..srv-N),
    поднимаем sing-box на нестандартных портах (mixed 0 = kernel-choose, clash_api 0), даём
    ~settle секунд на инициализацию, потом для каждого сервера дёргаем Clash API
    `/proxies/srv-<i>/delay?url=...&timeout=...` — sing-box сам делает handshake+GET и
    возвращает миллисекунды или таймаут. Останавливаем ядро.

    Отличие от старого tcp_ping: TCP-handshake ловит только «порт открыт», а сервер может
    сразу закрыть соединение после VLESS/Trojan-handshake — тогда мы дадим неверную «работает»
    оценку. Здесь sing-box реально проходит handshake + HTTP-запрос до target-url.

    Возврат: список миллисекунд в порядке `servers`. None для тех что не ответили в лимит.
    Медленнее чем tcp_ping (~5-10 сек на 30 серверов вместо 1-2), но честнее."""
    if not servers:
        return []

    if any(xray_bridge.requires_xray(profile) or external_clients.requires_external(profile)
           or profile.get("nativeOptions") for profile in servers):
        from concurrent.futures import ThreadPoolExecutor
        core = Core()
        try:
            core.start(servers, {"portMixed": _free_loopback_port(), "rtRegionDirect": False})
            time.sleep(settle)
            targets = [server_tag(i) for i in range(len(servers))] if len(servers) > 1 else [PROXY_TAG]
            with ThreadPoolExecutor(max_workers=min(20, len(targets))) as pool:
                return list(pool.map(lambda tag: core.control.delay(url, timeout_ms, tag), targets))
        finally:
            core.stop()

    control = ClashControl()

    # Строим конфиг вручную (не через gen_config — там TUN/rules не нужны, лишний overhead)
    outbounds = [{"type": "direct", "tag": "direct"}]
    endpoints: list = []
    member_tags: list = []
    for i, s in enumerate(servers):
        tag = server_tag(i)
        ob, ep = _build_server_member(s, tag, {})
        if ob:
            outbounds.append(ob)
        if ep:
            endpoints.append(ep)
        member_tags.append(tag)
    outbounds.append({
        "type": "urltest", "tag": "proxy",
        "outbounds": member_tags,
        "url": url, "interval": "3m",
    })

    cfg = {
        "log": {"level": "error"},
        "experimental": {
            "clash_api": {"external_controller": control.address, "secret": control.secret},
        },
        "outbounds": outbounds,
        "route": {"final": "proxy"},
    }
    if endpoints:
        cfg["endpoints"] = endpoints

    proc = None
    with tempfile.TemporaryDirectory(prefix="kitsune-ping-") as directory:
        cfg_path = Path(directory) / "config.json"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        try:
            proc = subprocess.Popen(core_cmd() + ["run", "-c", str(cfg_path)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    **_hidden_kwargs())
            time.sleep(settle)
            if proc.poll() is not None:
                return [None] * len(servers)
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(20, len(member_tags))) as pool:
                return list(pool.map(lambda tag: control.delay(url, timeout_ms, tag), member_tags))
        finally:
            _stop_process(proc)


def tcp_ping(host: str, port: int, timeout: float = 3.0) -> int | None:
    """TCP handshake ping до `host:port` НАПРЯМУЮ (без прокси/VPN).
    Замеряет время SYN → SYN-ACK. Позволяет быстро проверить достижимость сервера
    даже когда VPN не подключён. None если connect не удался."""
    if not host or not port:
        return None
    import socket
    t = time.monotonic()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return int((time.monotonic() - t) * 1000)
    except Exception:
        return None


def http_head_delay(url: str = "http://www.gstatic.com/generate_204",
                    proxy_port: int = MIXED_PORT,
                    timeout: float = 5.0) -> int | None:
    """HTTP HEAD delay через mixed-proxy (127.0.0.1:proxy_port). Замер round-trip.
    Отличается от Clash-API delay (там GET через selector-outbound) — этот способ
    работает и до подключения к серверу, если mixed-proxy уже поднят."""
    if not url:
        return None
    proxy = f"http://{CLASH_HOST}:{int(proxy_port)}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    req = urllib.request.Request(url, method="HEAD",
                                  headers={"User-Agent": "Kitsune/1.0"})
    t = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as _r:
            return int((time.monotonic() - t) * 1000)
    except Exception:
        return None


def tcp_ping(host: str, port: int = 443, timeout: float = 2.0) -> int | None:
    """Реальный TCP-connect пинг до endpoint сервера (мс). None если недоступен."""
    if not host:
        return None
    try:
        t = time.monotonic()
        with socket.create_connection((host, int(port)), timeout=timeout):
            return int((time.monotonic() - t) * 1000)
    except Exception:
        return None


def exit_ip(port: int = MIXED_PORT, timeout: float = 6.0) -> str | None:
    """Внешний IP через mixed-прокси ядра (подтверждает, что трафик идёт в туннель)."""
    proxy = f"http://{CLASH_HOST}:{int(port)}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            with opener.open(url, timeout=timeout) as r:
                ip = r.read().decode("utf-8").strip()
                if ip:
                    return ip
        except Exception:
            continue
    return None


# Cloudflare Speed CDN — самый стабильный/быстрый endpoint, возвращает любой объём байт.
# Альтернатива: http://speedtest.tele2.net/5MB.zip — но Cloudflare надёжнее.
# 16 МБ: с запасом, чтобы быстрые линки не упёрлись в потолок до SPEEDTEST_MAX_SECONDS
SPEEDTEST_URL = "https://speed.cloudflare.com/__down?bytes=16000000"
SPEEDTEST_MAX_SECONDS = 6.0
SPEEDTEST_SAMPLE_INTERVAL = 0.15        # шаг live-замера (≈7 кадров/сек, плавно в UI)


def speedtest_via_proxy(port: int, url: str = SPEEDTEST_URL,
                        timeout: float = 8.0, on_sample=None) -> dict | None:
    """Измеряет throughput скачиванием url через mixed-прокси ядра.
    Останавливается через SPEEDTEST_MAX_SECONDS — на быстрых линках получим точный
    замер, на медленных — то что успело пройти за лимит.
    on_sample(mbps) — необязательный колбэк для live-обновления UI (раз в ~150ms).
    Возвращает {bytes, seconds, mbps} (MB/s, decimal) или None при ошибке."""
    proxy = f"http://{CLASH_HOST}:{int(port)}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Kitsune/1.0"})
        start = time.monotonic()
        last_emit = start
        with opener.open(req, timeout=timeout) as r:
            read = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                read += len(chunk)
                now = time.monotonic()
                elapsed = now - start
                if on_sample and now - last_emit >= SPEEDTEST_SAMPLE_INTERVAL and elapsed > 0.05:
                    try:
                        on_sample((read / elapsed) / (1024 * 1024))
                    except Exception:
                        pass
                    last_emit = now
                if elapsed >= SPEEDTEST_MAX_SECONDS:
                    break
        elapsed = time.monotonic() - start
    except Exception:
        return None
    if elapsed <= 0 or read < 32 * 1024:    # меньше 32КБ = неактуальный замер (rate-limit / cutoff)
        return None
    mbps = (read / elapsed) / (1024 * 1024)
    return {"bytes": read, "seconds": elapsed, "mbps": round(mbps, 2)}


def lookup_ip_info(port: int | None = None, timeout: float = 6.0) -> dict | None:
    """Sanity-check: {ip, country, country_code, city, org} либо None.

    port=None → запрос напрямую, минуя туннель (увидим РЕАЛЬНЫЙ IP — для случая «VPN не работает»);
    port=N    → запрос через mixed-проксю ядра (увидим IP exit-нода).

    Используем 2 провайдера с fallback'ом — ipapi.co и ip-api.com — у обоих rate-limit
    в районе 1 запрос/сек, для on-demand кнопки достаточно."""
    if port:
        proxy = f"http://{CLASH_HOST}:{int(port)}"
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    else:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for url in ("https://ipapi.co/json/", "https://ipwho.is/"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Kitsune/1.0"})
            with opener.open(req, timeout=timeout) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
        except Exception:
            continue
        # унифицируем поля — у провайдеров разные имена
        ip = d.get("ip") or d.get("query") or ""
        if not ip:
            continue
        return {
            "ip":           ip,
            "country":      d.get("country_name") or d.get("country") or "",
            "country_code": (d.get("country_code") or d.get("countryCode") or "").upper(),
            "city":         d.get("city") or "",
            "org":          d.get("org") or d.get("isp") or "",
        }
    return None


def _stop_process(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)


class Core:
    """Жизненный цикл процесса sing-box."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._xray_proc: subprocess.Popen | None = None
        self._external_procs: list[subprocess.Popen] = []
        self._runtime: tempfile.TemporaryDirectory | None = None
        self.control: ClashControl | None = None

    def start(self, server: dict | None, settings: dict | None = None,
              on_log=None) -> None:
        """Запуск ядра. `on_log(line)` — опц. callback для построчного захвата stdout/stderr.
        Колбэк вызывается из ФОНОВОГО потока — потребитель сам отвечает за thread-safety."""
        self.stop()
        control = ClashControl()
        runtime = tempfile.TemporaryDirectory(prefix="kitsune-run-")
        try:
            directory = Path(runtime.name)
            local = dict(settings or {})
            ephemeral = bool(local.pop("_ephemeral_config", False))
            allocated = {int(control.address.rsplit(":", 1)[1]), int(local.get("portMixed") or MIXED_PORT)}

            def reserve_port() -> int:
                port = _free_loopback_port()
                while port in allocated:
                    port = _free_loopback_port()
                allocated.add(port)
                return port

            profiles, bridge, ports = xray_bridge.prepare_profiles(server, directory, reserve_port)
            profiles, plans = external_clients.prepare_profiles(profiles, directory, reserve_port)
            bridge_processes = {str(plan.executable) for plan in plans}
            if bridge:
                bridge_processes.add(str(xray_bridge.XRAY_EXE))
            if bridge_processes:
                # The bridge's upstream sockets must leave through the physical network.
                local["_bridge_processes"] = sorted(bridge_processes)
            cfg = gen_config(profiles, local)
            cfg_path = Path(runtime.name) / "config.json"
            cfg["experimental"] = {
                "clash_api": {"external_controller": control.address, "secret": control.secret},
                "cache_file": {"enabled": True, "path": str(Path(runtime.name) / "cache.db")},
            }
            ok, msg = check_config(cfg, through_stdin=True) if ephemeral else check_config(cfg)
            if not ok:
                raise RuntimeError("Невалидный конфиг: " + msg)
            serialized = json.dumps(cfg, ensure_ascii=False)
            if not ephemeral:
                cfg_path.write_text(serialized, encoding="utf-8")
            if bridge:
                self._xray_proc = _start_xray(bridge, ports)
            for plan in plans:
                proc = subprocess.Popen(plan.command, cwd=directory, env=plan.env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_hidden_kwargs())
                self._external_procs.append(proc)
                external_clients.wait_for_auth(plan, proc)
            self._proc = subprocess.Popen(
                core_cmd() + ["run", "-c", "stdin" if ephemeral else str(cfg_path)],
                stdin=subprocess.PIPE if ephemeral else None,
                stdout=subprocess.PIPE if on_log else subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", bufsize=1, **_hidden_kwargs())
            if ephemeral:
                with self._proc.stdin as stream:
                    stream.write(serialized)
        except Exception:
            _stop_process(self._proc)
            self._proc = None
            _stop_process(self._xray_proc)
            self._xray_proc = None
            for proc in self._external_procs:
                _stop_process(proc)
            self._external_procs.clear()
            runtime.cleanup()
            raise
        self._runtime = runtime
        self.control = control
        if on_log is not None:
            proc = self._proc

            def pump() -> None:
                with proc.stdout:
                    for line in proc.stdout:
                        try:
                            on_log(line.rstrip("\r\n"))
                        except Exception:
                            pass

            threading.Thread(target=pump, daemon=True).start()

    def stop(self) -> None:
        _stop_process(self._proc)
        self._proc = None
        _stop_process(self._xray_proc)
        self._xray_proc = None
        for proc in self._external_procs:
            _stop_process(proc)
        self._external_procs.clear()
        self.control = None
        if self._runtime is not None:
            self._runtime.cleanup()
            self._runtime = None

    def running(self) -> bool:
        return (self._proc is not None and self._proc.poll() is None
                and (self._xray_proc is None or self._xray_proc.poll() is None)
                and all(proc.poll() is None for proc in self._external_procs))


def _start_xray(config: Path, ports: list[int]) -> subprocess.Popen:
    xray_bridge.check_xray(config)
    proc = subprocess.Popen([str(xray_bridge.XRAY_EXE), "run", "-c", str(config)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_hidden_kwargs())
    deadline = time.monotonic() + 3
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("Xray stopped before its bridge was ready")
            if all(port_listening(port) for port in ports):
                return proc
            time.sleep(0.03)
        raise TimeoutError("Xray local bridge did not start")
    except Exception:
        _stop_process(proc)
        raise


def validate_profile(profile: dict) -> tuple[bool, str]:
    if external_clients.requires_external(profile):
        with tempfile.TemporaryDirectory(prefix="kitsune-client-check-") as directory:
            transformed = external_clients.validate_profile(profile, Path(directory), _free_loopback_port)
            return check_config(gen_config(transformed, {}))
    if not xray_bridge.requires_xray(profile):
        return check_config(gen_config(profile, {}))
    with tempfile.TemporaryDirectory(prefix="kitsune-xray-check-") as directory:
        transformed, config, _ = xray_bridge.prepare_profiles(profile, Path(directory), _free_loopback_port)
        xray_bridge.check_xray(config)
        return check_config(gen_config(transformed, {}))

"""Configuration and Windows tunnel-service adapter for AmneziaWG."""

import re
import subprocess
import urllib.request

from ..shared.paths import CORE_DIR, state_dir
from ..shared.windows_system import _hidden_kwargs


# ---- AmneziaWG (dual-core: для AWG-серверов отдельный binary) ----
_AWG_DIR = CORE_DIR / "amneziawg"
_AWG_EXE = _AWG_DIR / "amneziawg.exe"
_AWG_KEYS = ("jc", "jmin", "jmax", "s0", "s1", "s2", "s3", "s4",
             "h1", "h2", "h3", "h4", "i1", "i2", "i3", "i4", "i5")


def parse_awg_header(value: str | int) -> str | int:
    parts = str(value).strip().split("-", 1)
    if any(not re.fullmatch(r"[0-9]{1,10}", part.strip()) for part in parts):
        raise ValueError(f"Invalid AmneziaWG header value: {value!r}")
    numbers = [int(part) for part in parts]
    if numbers != sorted(numbers) or numbers[-1] > 0xFFFFFFFF:
        raise ValueError(f"Invalid AmneziaWG header range: {value!r}")
    return numbers[0] if len(numbers) == 1 else f"{numbers[0]}-{numbers[1]}"


def is_awg_profile(s: dict) -> bool:
    """True если в server-dict присутствует хотя бы одно AWG-поле обфускации."""
    return isinstance(s, dict) and any(s.get(k) is not None for k in _AWG_KEYS)


def awg_available() -> bool:
    """Check that the driver and both executables needed for AWG are bundled."""
    return all((_AWG_DIR / name).is_file() for name in ("amneziawg.exe", "awg.exe", "wintun.dll"))


def awg_tunnel_name(server: dict) -> str:
    """Стабильное имя tunnel-сервиса в Windows. Используется для install/uninstall/status.
    Должно совпадать с basename .conf файла без расширения (это требование amneziawg.exe)."""
    # ограничиваем длину и спецсимволы — Windows service name max 80 chars
    addr = (server.get("address") or "awg").lower()
    addr = re.sub(r"[^a-z0-9._-]", "_", addr)[:24]
    port = server.get("port", "")
    return f"kitsune_{addr}_{port}"


def gen_awg_conf(server: dict) -> str:
    """Профиль -> текстовый .conf формата amneziawg-windows-client.
    Структура совпадает с WireGuard .conf + AmneziaWG-обфускацией (Jc/Jmin/Jmax/S1-S4/H1-H4/I1-I5)."""
    pk = server.get("wgKey", "")
    addr = server.get("localAddr") or "10.66.66.2/32"
    if isinstance(addr, list):
        addr = ", ".join(addr)
    mtu = int(server.get("mtu") or 1280)

    lines = ["[Interface]",
             f"PrivateKey = {pk}",
             f"Address = {addr}"]
    if server.get("wgDns"):
        lines.append(f"DNS = {server['wgDns']}")
    lines.append(f"MTU = {mtu}")
    # AWG-поля если есть — пишем в правильном регистре (Jc, Jmin, ...) как ждёт amneziawg
    for k in ("jc", "jmin", "jmax", "s0", "s1", "s2", "s3", "s4",
              "h1", "h2", "h3", "h4"):
        v = server.get(k)
        if v is not None:
            value = parse_awg_header(v) if k.startswith("h") else int(v)
            lines.append(f"{k.capitalize()} = {value}")
    for k in ("i1", "i2", "i3", "i4", "i5"):
        v = server.get(k)
        if v:
            lines.append(f"{k.upper()} = {v}")

    peer_endpoint = f"{server.get('address','')}:{int(server.get('port') or 51820)}"
    allowed = server.get("allowedIps") or "0.0.0.0/0, ::/0"
    if isinstance(allowed, list):
        allowed = ", ".join(allowed)
    lines += ["",
              "[Peer]",
              f"PublicKey = {server.get('peerKey','')}",
              f"Endpoint = {peer_endpoint}",
              f"AllowedIPs = {allowed}"]
    if server.get("psk"):
        lines.append(f"PresharedKey = {server['psk']}")
    # Initiate the first handshake even when no application has sent traffic yet.
    lines.append(f"PersistentKeepalive = {int(server.get('keepAlive', 25))}")
    return "\n".join(lines) + "\n"


def awg_install_tunnel(conf_text: str, name: str, on_log=None) -> tuple[bool, str]:
    """Запускает amneziawg.exe /installtunnelservice <name>.conf — создаёт Windows-service
    с Wintun-туннелем. Требует admin (elevation). Имя .conf должно совпадать с именем service.
    Возвращает (ok, msg). msg = stderr/stdout если ошибка, иначе путь к .conf."""
    if not awg_available():
        return False, "amneziawg.exe не найден в core/amneziawg/"
    # amneziawg.exe сервис: имя service = basename .conf без расширения
    conf_dir = state_dir() / "awg"
    conf_dir.mkdir(parents=True, exist_ok=True)
    conf_path = conf_dir / f"{name}.conf"
    try:
        conf_path.write_text(conf_text, encoding="utf-8")
        r = subprocess.run([str(_AWG_EXE), "/installtunnelservice", str(conf_path)],
                           capture_output=True, text=True, errors="replace", timeout=15, **_hidden_kwargs())
        if on_log:
            try: on_log(f"[awg install] exit={r.returncode} {r.stdout.strip()} {r.stderr.strip()}")
            except Exception: pass
        if r.returncode != 0:
            awg_force_remove_tunnel(name)
            return False, (r.stderr or r.stdout or "exit code != 0")[:300]
        # КРИТИЧНО: amneziawg ставит сервис в startup type Auto (стартует при boot).
        # Это означает что если Kitsune закроется/упадёт без disconnect — туннель оживёт
        # сам после reboot. Меняем на demand (MANUAL) — только мы решаем когда запускать.
        # Incident 2026-06-29 — см. memory feedback_kitsune_workflow.md.
        mode = subprocess.run(["sc.exe", "config", f"AmneziaWGTunnel${name}", "start=", "demand"],
                              capture_output=True, text=True, errors="replace", timeout=5, **_hidden_kwargs())
        if mode.returncode != 0:
            awg_force_remove_tunnel(name)
            return False, (mode.stderr or mode.stdout or "Could not set service startup mode")[:300]
        return True, str(conf_path)
    except Exception as e:
        awg_force_remove_tunnel(name)
        return False, f"{type(e).__name__}: {e}"


def awg_uninstall_tunnel(name: str) -> tuple[bool, str]:
    """Удаляет tunnel-service по имени. /uninstalltunnelservice требует имя без .conf."""
    if not awg_available():
        return False, "amneziawg.exe не найден"
    try:
        r = subprocess.run([str(_AWG_EXE), "/uninstalltunnelservice", name],
                           capture_output=True, text=True, timeout=10, **_hidden_kwargs())
        if r.returncode != 0:
            return False, (r.stderr or r.stdout or "exit != 0")[:300]
        (state_dir() / "awg" / f"{name}.conf").unlink(missing_ok=True)
        return True, ""
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def awg_list_kitsune_tunnels() -> list[str]:
    """Список имён всех Windows-сервисов `AmneziaWGTunnel$kitsune_*` (наших orphans).
    Используется для cleanup на старте Backend и при выходе — найти любые туннели
    оставшиеся от прошлой сессии (crash, killed Kitsune, system shutdown без disconnect).
    sc.exe отдаёт вывод в OEM (cp866 на ру-локали) — берём через bytes+ignore чтобы не падать."""
    try:
        r = subprocess.run(["sc", "query", "type=", "service", "state=", "all"],
                           capture_output=True, timeout=10, **_hidden_kwargs())
        if r.returncode != 0:
            return []
        # имена сервисов всегда ASCII — берём ignore-decode чтобы не споткнуться о русские описания
        text = (r.stdout or b"").decode("ascii", errors="ignore")
        out = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("SERVICE_NAME:"):
                svc = line.split(":", 1)[1].strip()
                # формат: AmneziaWGTunnel$kitsune_<addr>_<port>
                if svc.startswith("AmneziaWGTunnel$kitsune_"):
                    out.append(svc.split("$", 1)[1])
        return out
    except Exception:
        return []


def awg_force_remove_tunnel(name: str) -> None:
    """Жёсткое удаление tunnel-сервиса. Сначала пробуем штатный
    amneziawg.exe /uninstalltunnelservice (если есть), потом sc stop/delete как fallback.
    Тихо игнорируем ошибки — на старте Backend важнее не упасть чем точно отчитаться."""
    ok, _ = awg_uninstall_tunnel(name)
    if ok:
        return
    svc = f"AmneziaWGTunnel${name}"
    for cmd in (["sc.exe", "stop", svc], ["sc.exe", "delete", svc]):
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=10, **_hidden_kwargs())
        except Exception:
            pass
    try:
        (state_dir() / "awg" / f"{name}.conf").unlink(missing_ok=True)
    except OSError:
        pass


def awg_tunnel_running(name: str) -> bool:
    """True если Windows-service AmneziaWGTunnel$<name> в статусе Running. Используется
    watchdog'ом Backend (заменяет port_listening для AWG-серверов — у них нет proxy-порта).
    sc.exe вывод в OEM (cp866 на ру-локали) — поэтому bytes+ascii-ignore вместо text=True."""
    try:
        r = subprocess.run(["sc", "query", f"AmneziaWGTunnel${name}"],
                           capture_output=True, timeout=5, **_hidden_kwargs())
        return r.returncode == 0 and b"RUNNING" in (r.stdout or b"")
    except Exception:
        return False


def awg_iface_stats(name: str) -> tuple[int, int] | None:
    """rx/tx bytes для AmneziaWG-туннеля через `awg.exe show <iface>` (аналог wg show).
    Возвращает (rx_bytes, tx_bytes) или None если интерфейс не найден / awg.exe нет.
    Используется графиком трафика когда активен AWG (clash_api от sing-box недоступен — его нет)."""
    awg_cli = _AWG_DIR / "awg.exe"
    if not awg_cli.exists():
        return None
    try:
        r = subprocess.run([str(awg_cli), "show", name, "transfer"],
                           capture_output=True, text=True, timeout=3, **_hidden_kwargs())
        if r.returncode != 0:
            return None
        # формат: "<peer-pubkey>\t<rx-bytes>\t<tx-bytes>" по одной строке на peer
        rx = tx = 0
        for line in (r.stdout or "").splitlines():
            parts = line.strip().split("\t")
            if len(parts) >= 3:
                try:
                    rx += int(parts[1]); tx += int(parts[2])
                except ValueError:
                    continue
        return (rx, tx)
    except Exception:
        return None


def awg_peer_handshake(name: str, peer: str) -> int:
    """Return the peer's most recent verified handshake as a Unix timestamp."""
    try:
        result = subprocess.run([str(_AWG_DIR / "awg.exe"), "show", name, "latest-handshakes"],
                                capture_output=True, text=True, timeout=3, **_hidden_kwargs())
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                public_key, _, timestamp = line.partition("\t")
                if public_key == peer:
                    return int(timestamp)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return 0


def awg_tunnel_exit_ip(timeout: float = 6.0) -> str | None:
    """После старта AWG-туннеля весь трафик идёт через него (системно, не через proxy-порт).
    Здесь просто резолвим публичный IP через прямой HTTP — он попадёт в AWG-туннель."""
    for url in ("http://api.ipify.org", "http://ifconfig.me/ip"):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                ip = r.read().decode("utf-8").strip()
                if ip:
                    return ip
        except Exception:
            continue
    return None

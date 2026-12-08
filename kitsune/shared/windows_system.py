"""Windows process options, firewall rules, and application discovery."""

import json
import re
import subprocess


# Глобальные kwargs для subprocess: CREATE_NO_WINDOW флаг + STARTUPINFO с SW_HIDE.
# Без этого даже PyInstaller-собранный exe с console=False может кратковременно
# мигнуть консолью при запуске дочернего процесса (sing-box, schtasks, netsh).
def _hidden_kwargs() -> dict:
    flags = 0x08000000 if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    kw = {"creationflags": flags}
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0      # SW_HIDE
        kw["startupinfo"] = si
    except AttributeError:
        pass    # не Windows
    return kw


def scan_apps_raw() -> list[dict]:
    """Сканер установленных приложений Windows: .lnk из Start Menu → exe. [{name, exe}].
    Использует WScript.Shell COM (через PowerShell) для резолва ярлыков. Фильтрует шум (uninstall/readme/help).
    Кодировки: явно ставим UTF-8 на стороне PS (иначе на ру-локали кириллица в именах ярлыков становится
    мусором из-за дефолтного cp866/UTF-16, и фильтр шума «Удалить»/«Справка» перестаёт срабатывать)."""
    ps = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding           = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'SilentlyContinue'
$wsh = New-Object -ComObject WScript.Shell
$paths = @(
    "$env:ProgramData\Microsoft\Windows\Start Menu\Programs",
    "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
)
$out = New-Object System.Collections.ArrayList
foreach ($d in $paths) {
    if (Test-Path $d) {
        Get-ChildItem -Path $d -Recurse -Filter *.lnk -Force | ForEach-Object {
            try {
                $sc = $wsh.CreateShortcut($_.FullName)
                $t = $sc.TargetPath
                if ($t -and $t.ToLower().EndsWith('.exe')) {
                    [void]$out.Add([pscustomobject]@{
                        name = [System.IO.Path]::GetFileNameWithoutExtension($_.Name);
                        exe  = $t
                    })
                }
            } catch { }
        }
    }
}
$out | ConvertTo-Json -Compress
"""
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=30, **_hidden_kwargs(),
        )
        text = (r.stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if isinstance(data, dict):
            data = [data]
        noise_re = re.compile(r"\b(uninstall|deinstall|readme|license|help|удалить|справка|помощь|documentation|release\s*notes?)\b", re.I)
        by_key = {}
        for item in data:
            exe = (item.get("exe") or "").strip()
            name = (item.get("name") or "").strip()
            if not exe or not name:
                continue
            if noise_re.search(name):
                continue
            key = exe.split("\\")[-1].lower()
            if key not in by_key:
                by_key[key] = {"name": name, "exe": exe}
        return sorted(by_key.values(), key=lambda x: x["name"].lower())
    except Exception:
        return []


# ---- kill-switch через Windows Firewall ----
KS_RULE_NAME = "Kitsune-KillSwitch-BlockOut"


def firewall_block_all_outbound() -> bool:
    """Добавить правило netsh, блокирующее весь исходящий трафик. Требует админ-прав.
    Повторный вызов контролирует Backend."""
    try:
        r = subprocess.run(
            ["netsh", "advfirewall", "firewall", "add", "rule",
             f"name={KS_RULE_NAME}", "dir=out", "action=block",
             "enable=yes", "profile=any"],
            capture_output=True, text=True, timeout=5, **_hidden_kwargs())
        return r.returncode == 0
    except Exception:
        return False


def firewall_unblock_all() -> bool:
    """Снять правило Kitsune и вернуть результат Windows."""
    try:
        result = subprocess.run(
            ["netsh", "advfirewall", "firewall", "delete", "rule",
             f"name={KS_RULE_NAME}"],
            capture_output=True, text=True, timeout=5, **_hidden_kwargs())
        return result.returncode == 0
    except Exception:
        return False


def is_admin() -> bool:
    """Запущены ли мы с правами администратора (нужно для TUN)."""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# ---- Cleanup for the scheduled task created by older releases ----
ELEVATE_TASK_NAME = "Kitsune\\AutoElevate"


def _schtasks(*args: str) -> int:
    """Запуск schtasks.exe без появления окна, возвращает returncode."""
    try:
        return subprocess.run(["schtasks", *args], capture_output=True,
                              timeout=10, **_hidden_kwargs()).returncode
    except Exception:
        return 1


def has_elevate_task() -> bool:
    """True если задача Kitsune\\AutoElevate уже зарегистрирована."""
    return _schtasks("/query", "/tn", ELEVATE_TASK_NAME) == 0


def uninstall_elevate_task() -> bool:
    """Remove the legacy scheduled task."""
    return _schtasks("/delete", "/tn", ELEVATE_TASK_NAME, "/f") == 0

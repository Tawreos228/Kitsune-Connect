"""Use existing current-user IKEv2 profiles without changing the Windows phonebook."""

import json
import os
import subprocess
import time
from pathlib import Path

from ..shared.windows_system import _hidden_kwargs


_PROFILE_QUERY = """$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$entries = @(Get-VpnConnection | Where-Object { [string]$_.TunnelType -eq 'Ikev2' } |
    ForEach-Object { @{name = $_.Name; status = [string]$_.ConnectionStatus} })
ConvertTo-Json -InputObject $entries -Compress
"""

ERROR_INTERACTIVE_MODE = 703


def _system_exe(relative: str) -> str:
    return str(Path(os.environ["SystemRoot"]) / "System32" / relative)


def profiles() -> dict[str, str]:
    result = subprocess.run(
        [_system_exe(r"WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile", "-NonInteractive",
         "-Command", _PROFILE_QUERY],
        capture_output=True, encoding="utf-8-sig", errors="replace", timeout=8, **_hidden_kwargs(),
    )
    if result.returncode:
        raise OSError("Could not read the current user's Windows VPN profiles")
    return {entry["name"]: entry["status"].lower() for entry in json.loads(result.stdout)}


def _validate_name_syntax(name: str) -> None:
    if not name or name.startswith("/") or any(ord(char) < 32 or char == '"' for char in name):
        raise ValueError("Invalid Windows VPN profile name")


def validate_name(name: str) -> None:
    _validate_name_syntax(name)
    if name not in profiles():
        raise ValueError("Select an existing current-user Windows IKEv2 profile")


def _phonebook() -> Path:
    # Explicit phonebook prevents rasdial from resolving a duplicate all-users entry.
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Network" / "Connections" / "Pbk" / "rasphone.pbk"


def _dial_args(name: str) -> list[str]:
    return [_system_exe("rasdial.exe"), name, f"/phonebook:{_phonebook()}"]


def _phone_args(action: str, name: str) -> list[str]:
    return [_system_exe("rasphone.exe"), "-f", str(_phonebook()), action, name]


class Ikev2Session:
    def __init__(self, name: str, *, allow_prompt: bool = True) -> None:
        _validate_name_syntax(name)
        status = profiles().get(name)
        if status is None:
            raise ValueError("Select an existing current-user Windows IKEv2 profile")
        if status != "disconnected":
            raise RuntimeError("The Windows VPN profile is already active outside Kitsune")
        self.name = name
        self._allow_prompt = allow_prompt
        self._dial = subprocess.Popen(_dial_args(name), stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, **_hidden_kwargs())

    def result(self) -> int | None:
        code = self._dial.poll()
        if code != ERROR_INTERACTIVE_MODE or not self._allow_prompt:
            return code
        self._allow_prompt = False
        try:
            self._dial = subprocess.Popen(
                _phone_args("-d", self.name),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError:
            return code
        return None

    def connected(self) -> bool:
        return profiles().get(self.name) == "connected"

    def close(self) -> None:
        if self._dial.poll() is None:
            self._dial.terminate()
            try:
                self._dial.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._dial.kill()
                self._dial.wait(timeout=3)
        status = profiles().get(self.name)
        if status in (None, "disconnected"):
            return
        # rasdial /disconnect cannot be combined with /phonebook and prints
        # usage with a successful exit code. Rasphone can target the same book.
        subprocess.run(_phone_args("-h", self.name), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=8, **_hidden_kwargs())
        deadline = time.monotonic() + 5
        while profiles().get(self.name) not in (None, "disconnected"):
            if time.monotonic() >= deadline:
                raise OSError("Windows could not disconnect the IKEv2 tunnel")
            time.sleep(0.1)

"""Own and restore the Windows proxy values installed by Kitsune."""

import ctypes
import json
import os
import tempfile
import winreg
from pathlib import Path


_KEY = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
_VALUES = ("ProxyEnable", "ProxyServer", "ProxyOverride")


class SystemProxy:
    def __init__(self, journal: Path) -> None:
        self._journal = journal

    @staticmethod
    def _read(key) -> dict:
        result = {}
        for name in _VALUES:
            try:
                value, kind = winreg.QueryValueEx(key, name)
                result[name] = [value, kind]
            except FileNotFoundError:
                result[name] = None
        return result

    @staticmethod
    def _write(key, name: str, entry) -> None:
        if entry is None:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass
        else:
            value, kind = entry
            winreg.SetValueEx(key, name, 0, kind, value)

    @staticmethod
    def _notify() -> None:
        ctypes.windll.Wininet.InternetSetOptionW(0, 39, 0, 0)
        ctypes.windll.Wininet.InternetSetOptionW(0, 37, 0, 0)

    @staticmethod
    def _owned(port: int) -> dict:
        return {
            "ProxyEnable": [1, winreg.REG_DWORD],
            "ProxyServer": [f"127.0.0.1:{port}", winreg.REG_SZ],
            "ProxyOverride": ["<local>", winreg.REG_SZ],
        }

    def enable(self, port: int) -> None:
        self.restore()
        owned = self._owned(port)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
            previous = self._read(key)
            # The journal must be durable before any registry value changes.
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                             dir=self._journal.parent, prefix=".proxy-") as stream:
                staged = Path(stream.name)
                try:
                    json.dump({"port": port, "previous": previous}, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                except Exception:
                    stream.close()
                    staged.unlink(missing_ok=True)
                    raise
            try:
                os.replace(staged, self._journal)
                for name in ("ProxyServer", "ProxyOverride", "ProxyEnable"):
                    self._write(key, name, owned[name])
            finally:
                staged.unlink(missing_ok=True)
        self._notify()

    def restore(self) -> None:
        try:
            record = json.loads(self._journal.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        previous = record["previous"]
        port = record["port"]
        if type(port) is not int or not 1 <= port <= 65535 or set(previous) != set(_VALUES):
            raise ValueError("Invalid system proxy recovery file")
        owned = self._owned(port)
        changed = False
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
            current = self._read(key)
            # A mix of old and owned values can result from an interrupted apply/restore.
            if all(current[name] in (previous[name], owned[name]) for name in _VALUES):
                for name in _VALUES:
                    if current[name] != previous[name]:
                        self._write(key, name, previous[name])
                        changed = True
        self._journal.unlink(missing_ok=True)
        if changed:
            self._notify()

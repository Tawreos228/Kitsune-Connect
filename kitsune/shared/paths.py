"""Paths shared by the source checkout and the packaged application."""

import os
from pathlib import Path


RESOURCE_ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = RESOURCE_ROOT / "assets"
CORE_DIR = RESOURCE_ROOT / "core"
QML_DIR = RESOURCE_ROOT / "qml"


def state_dir() -> Path:
    """Папка для персистентного состояния (groups/settings) — %LocalAppData%\\Kitsune."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    p = Path(base) / "Kitsune"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return p

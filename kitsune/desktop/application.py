"""Bootstrap the Windows desktop application."""

import ctypes
import subprocess
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from ..modules import tunnel as engine
from ..shared.paths import ASSETS_DIR, QML_DIR
from .backend import Backend
from .shell import AppController, HotkeyManager, SingleInstanceServer, _focus_existing_instance


def main() -> int:
    # single-instance: вторая попытка запуска просто фокусирует уже открытое окно.
    # --elevated пропускаем — это перезапуск через UAC, старый инстанс уже умирает.
    if "--elevated" not in sys.argv and _focus_existing_instance():
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("Kitsune")
    app.setOrganizationName("KitsuneVPN")
    app.setQuitOnLastWindowClosed(False)  # окно закрыли -> уходим в трей, не выходим

    # UIPI workaround: когда Kitsune запущен как admin (для TUN/AWG), Windows блокирует
    # WM_DROPFILES/WM_COPYDATA от low-integrity Explorer (drag-and-drop). Разрешаем явно.
    # Без этого юзер не может drag-and-drop'нуть .conf файл в окно — Windows тихо съест event.
    # Reference: msdn ChangeWindowMessageFilterEx, MSGFLT_ALLOW.
    if engine.is_admin():
        try:
            user32 = ctypes.windll.user32
            user32.ChangeWindowMessageFilter(0x0233, 1)  # WM_DROPFILES = 0x233, MSGFLT_ADD = 1
            user32.ChangeWindowMessageFilter(0x004A, 1)  # WM_COPYDATA
            user32.ChangeWindowMessageFilter(0x0049, 1)  # WM_COPYGLOBALDATA
        except Exception:
            pass    # старая версия Windows / нет user32 — drag-and-drop в elevated всё равно не сработает

    icon_path = ASSETS_DIR / "icon.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    QQuickStyle.setStyle("Basic")

    backend = Backend()
    ctl = AppController(app, backend, QML_DIR)
    ctl.showUi()

    single = SingleInstanceServer()
    single.showRequested.connect(ctl.showUi)
    ctl._single = single  # держим ссылку, чтобы pipe не закрылся

    hotkeys = HotkeyManager(backend)          # глобальный хоткей вкл/выкл
    app.installNativeEventFilter(hotkeys)
    ctl._hotkeys = hotkeys                     # держим ссылку
    QTimer.singleShot(400, lambda: backend.startup("--connect-after-elevation" in sys.argv))

    import atexit, signal
    cleanup_done = False

    def _emergency_cleanup(*_):
        nonlocal cleanup_done
        if cleanup_done:
            return
        cleanup_done = True
        try:
            backend._stop_speedtest_on_exit()
        except (OSError, subprocess.SubprocessError) as exc:
            backend._logLine.emit(f"[speed test shutdown] {exc}")
        try:
            backend.disconnectVpn()
        except RuntimeError:
            # Qt may already have torn down its timers during interpreter exit.
            if backend._windows_vpn:
                try:
                    backend._windows_vpn.close()
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
            if backend._awg_tunnel_name:
                engine.awg_force_remove_tunnel(backend._awg_tunnel_name)
            backend._core.stop()
            backend._set_system_proxy(False)
            backend._release_firewall()

    atexit.register(_emergency_cleanup)
    app.aboutToQuit.connect(_emergency_cleanup)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGBREAK if hasattr(signal, 'SIGBREAK') else signal.SIGTERM):
        try: signal.signal(sig, lambda *_: app.quit())
        except Exception: pass

    if engine.is_admin() and engine.has_elevate_task():
        # Older releases registered silent elevation for user-writable executables.
        engine.uninstall_elevate_task()

    return app.exec()

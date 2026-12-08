"""Window, tray, hotkey, and single-instance integration."""

import ctypes
import os
import winreg
from ctypes import wintypes

from PySide6.QtCore import QObject, QAbstractNativeEventFilter, QMetaObject, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ..modules import tunnel as engine
from ..shared.paths import ASSETS_DIR
from .backend import Backend


SINGLETON_NAME = "Kitsune-Singleton-v1"


def _focus_existing_instance() -> bool:
    """Если уже запущенный Kitsune слушает Named Pipe — сказать ему «покажи окно» и выйти.
    Returns True когда сообщение доставлено и второй инстанс не нужен."""
    sock = QLocalSocket()
    sock.connectToServer(SINGLETON_NAME)
    if not sock.waitForConnected(500):
        return False
    sock.write(b"show")
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


class SingleInstanceServer(QObject):
    """Named Pipe-сервер: при подключении нового инстанса эмитит showRequested."""
    showRequested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        QLocalServer.removeServer(SINGLETON_NAME)  # подчищает зависший pipe после краша
        self._srv = QLocalServer(self)
        self._srv.newConnection.connect(self._on_new)
        self._srv.listen(SINGLETON_NAME)

    def _on_new(self) -> None:
        c = self._srv.nextPendingConnection()
        if c is None:
            return
        # данные могут уже лежать в буфере или прилететь через readyRead
        def handle():
            c.readAll()
            self.showRequested.emit()
            c.disconnectFromServer()
        c.readyRead.connect(handle)
        if c.bytesAvailable() > 0:
            handle()


class HotkeyManager(QAbstractNativeEventFilter):
    """Глобальный системный хоткей (Windows RegisterHotKey) — работает,
    даже когда окно свёрнуто в трей. Триггерит backend.toggle()."""

    WM_HOTKEY = 0x0312
    MOD_NOREPEAT = 0x4000
    HOTKEY_ID = 0xB001

    def __init__(self, backend: Backend) -> None:
        super().__init__()
        self._backend = backend
        self._u32 = ctypes.windll.user32
        self._registered = False
        backend.hotkeyChanged.connect(self.reregister)
        self.reregister()

    def reregister(self) -> None:
        try:
            if self._registered:
                self._u32.UnregisterHotKey(None, self.HOTKEY_ID)
                self._registered = False
            if self._backend._hotkey_enabled and not self._backend._hk_suspended and self._backend._hk_vk:
                ok = self._u32.RegisterHotKey(None, self.HOTKEY_ID,
                                              self._backend._hk_mods | self.MOD_NOREPEAT,
                                              self._backend._hk_vk)
                self._registered = bool(ok)
        except Exception:
            pass

    def nativeEventFilter(self, eventType, message):
        try:
            et = bytes(eventType)
        except Exception:
            et = eventType
        if et == b"windows_generic_MSG":
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == self.WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    self._backend.toggle()
            except Exception:
                pass
        return False, 0


def _windows_uses_light_theme() -> bool:
    """Текущая системная тема Windows = light. Через HKCU\\...\\Personalize\\SystemUsesLightTheme."""
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            0, winreg.KEY_READ)
        try:
            val, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
            return bool(val)
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False


def _adapt_tray_icon(path: str, light: bool) -> QIcon:
    """На светлой теме: добавляем тонкий белый ореол вокруг непрозрачного силуэта,
    чтобы тёмные пиксели иконки не сливались с белой панелью задач. На тёмной — оригинал."""
    if not light:
        return QIcon(path)
    pix = QPixmap(path)
    if pix.isNull():
        return QIcon(path)
    # маска: где у иконки альфа > 0 — закрашиваем белым (200/255 прозрачности)
    shadow = QPixmap(pix.size())
    shadow.fill(Qt.transparent)
    sp = QPainter(shadow)
    sp.drawPixmap(0, 0, pix)
    sp.setCompositionMode(QPainter.CompositionMode_SourceIn)
    sp.fillRect(shadow.rect(), QColor(255, 255, 255, 220))
    sp.end()
    # композим: маска смещённая в 8 направлениях + поверх оригинал
    out = QPixmap(pix.size())
    out.fill(Qt.transparent)
    op = QPainter(out)
    for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1),
                   (-1, -1), (1, 1), (1, -1), (-1, 1)]:
        op.drawPixmap(dx, dy, shadow)
    op.drawPixmap(0, 0, pix)
    op.end()
    return QIcon(out)


class AppController(QObject):
    """Трей + жизненный цикл UI. В трее QML-сцена полностью выгружается,
    остаётся только «движок» (backend) и иконка — чтобы не нагружать комп."""

    def __init__(self, app: QApplication, backend: Backend, qml_dir) -> None:
        super().__init__()
        self._app = app
        self._backend = backend
        self._qml_dir = qml_dir
        self._engine = None
        # снимок QML-настроек: переживает выгрузку UI И полный перезапуск приложения
        # (load с диска при __init__; save при unload UI / quit).
        self._snap = self._load_settings_snapshot()

        # кадры анимации трея: f00 = выглядывает (подключено) … fN = спрятан (отключено).
        # На светлой теме Windows добавляем белый ореол, чтобы тёмные пиксели иконки не сливались с панелью задач.
        tray_dir = ASSETS_DIR / "tray"
        light_theme = _windows_uses_light_theme()
        self._frames = []
        i = 0
        while os.path.exists(os.path.join(tray_dir, f"f{i:02d}.png")):
            self._frames.append(_adapt_tray_icon(os.path.join(tray_dir, f"f{i:02d}.png"), light_theme))
            i += 1
        self._nframes = len(self._frames)
        self._frame_idx = (self._nframes - 1) if self._nframes else 0   # старт — спрятан
        self._target_idx = self._frame_idx
        self._anim = QTimer(self)
        self._anim.setInterval(45)
        self._anim.timeout.connect(self._anim_step)

        self._tray = QSystemTrayIcon(self)
        if self._frames:
            self._tray.setIcon(self._frames[self._frame_idx])
        self._tray.setToolTip("Kitsune")
        self._menu = QMenu()
        self._tray.setContextMenu(self._menu)
        self._menu.aboutToShow.connect(self._rebuild_menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.show()

        backend.statusChanged.connect(self._on_status)
        backend.statsChanged.connect(self._refresh_tip)
        backend.serverChanged.connect(self._refresh_tip)
        self._on_status()

    # ---- анимация трея: китсунэ выглядывает/прячется ----
    def _on_status(self) -> None:
        st = self._backend._status
        if st == "connected":
            self._target_idx = 0                       # полностью выглянул
        elif st == "connecting":
            self._target_idx = max(0, self._nframes // 2)   # выглядывает наполовину
        else:
            self._target_idx = self._nframes - 1        # спрятался
        if self._frames and not self._anim.isActive():
            self._anim.start()
        self._refresh_tip()

    def _anim_step(self) -> None:
        if not self._frames:
            self._anim.stop()
            return
        if self._frame_idx < self._target_idx:
            self._frame_idx += 1
        elif self._frame_idx > self._target_idx:
            self._frame_idx -= 1
        else:
            self._anim.stop()
            return
        self._tray.setIcon(self._frames[self._frame_idx])

    def _refresh_tip(self) -> None:
        st = self._backend._status
        label = {"connected": "Подключено", "connecting": "Подключение…", "disconnected": "Отключено"}[st]
        if self._backend._firewall_blocked:
            label = "Интернет заблокирован"
        tip = "Kitsune · " + label
        if st == "connected":
            tip += f" · {self._backend._server} · {self._backend._ping} ms"
        self._tray.setToolTip(tip)

    # ---- меню трея ----
    def _rebuild_menu(self) -> None:
        m = self._menu
        m.clear()
        b = self._backend
        st = b._status
        head = {"connected": "● Подключено", "connecting": "◌ Подключение…", "disconnected": "○ Отключено"}[st]
        if b._firewall_blocked:
            head = "Интернет заблокирован"
        a = m.addAction(head)
        a.setEnabled(False)
        info = f"    {b._server} · {b._ping} ms" if st == "connected" else f"    {b._server}"
        a2 = m.addAction(info)
        a2.setEnabled(False)
        m.addSeparator()
        ac = m.addAction("Подключить")
        ac.setEnabled(st == "disconnected" and not b._firewall_blocked)
        ac.triggered.connect(b.connectVpn)
        ad = m.addAction("Снять блокировку" if b._firewall_blocked else "Отключить")
        ad.setEnabled(b._firewall_blocked or st in ("connected", "connecting"))
        ad.triggered.connect(b.disconnectVpn)
        sub = m.addMenu("Сменить сервер")
        for s in b._cur()["servers"]:
            name = s["country"] + " · " + s["city"]
            sa = sub.addAction(f"{name}    {s['ping']} ms")
            sa.setCheckable(True)
            sa.setChecked(s["id"] == b._server_id)
            sa.triggered.connect(lambda checked=False, server_id=s["id"]: b.selectServer(server_id))
        m.addSeparator()
        m.addAction("Показать окно", self.showUi)
        m.addAction("Выход", self.quit)

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.showUi()

    # ---- жизненный цикл UI ----
    @Slot()
    def showUi(self) -> None:
        if self._engine is None:
            self._engine = QQmlApplicationEngine()
            ctx = self._engine.rootContext()
            ctx.setContextProperty("backend", self._backend)
            ctx.setContextProperty("appCtl", self)
            self._engine.addImportPath(str(self._qml_dir))
            self._engine.load(str(self._qml_dir / "App" / "Main.qml"))
            roots0 = self._engine.rootObjects()
            if roots0 and self._snap is not None:
                roots0[0].setProperty("settingsSnapshot", self._snap)
                QMetaObject.invokeMethod(roots0[0], "importSettings")
        roots = self._engine.rootObjects() if self._engine else []
        if roots:
            w = roots[0]
            w.show()
            w.raise_()
            w.requestActivate()

    @Slot()
    def hideToTray(self) -> None:
        self._capture_settings()
        # уничтожаем сцену в следующем тике (нельзя из её же колбэка)
        QTimer.singleShot(0, self._destroy_ui)

    @Slot()
    def persistSettings(self) -> None:
        """Принудительно скинуть QML-snapshot на диск (для wizard'а, реактивных триггеров)."""
        self._capture_settings()

    def _capture_settings(self) -> None:
        try:
            roots = self._engine.rootObjects() if self._engine else []
            if roots:
                QMetaObject.invokeMethod(roots[0], "exportSettings")
                self._snap = roots[0].property("settingsSnapshot")
                self._backend.applyConfig(self._snap)
                self._save_settings_snapshot(self._snap)
        except Exception:
            pass

    # ---- settings persistence (диск %LocalAppData%\Kitsune\settings.json) ----
    def _settings_path(self):
        return engine.state_dir() / "settings.json"

    def _load_settings_snapshot(self):
        try:
            p = self._settings_path()
            if p.exists():
                return p.read_text(encoding="utf-8")
        except Exception:
            pass
        return None

    def _save_settings_snapshot(self, snap):
        try:
            self._settings_path().write_text(snap or "{}", encoding="utf-8")
        except Exception:
            pass

    def _destroy_ui(self) -> None:
        if self._engine is not None:
            self._engine.deleteLater()
            self._engine = None

    @Slot()
    def quit(self) -> None:
        try:
            # последний капчур настроек + сохранение groups (если UI был открыт)
            self._capture_settings()
            self._backend._save_state()
        except Exception:
            pass
        self._tray.hide()
        self._app.quit()

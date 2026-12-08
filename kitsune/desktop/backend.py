"""Expose Kitsune state and operations to the QML interface."""

import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from collections import deque
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QFileInfo, QIODevice, QObject, Property, QSaveFile, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QFileIconProvider

from ..modules import profiles
from ..modules import native_profiles
from ..modules import openvpn_profiles
from ..modules import masque_profiles
from ..modules import tunnel as engine
from ..modules import windows_ikev2
from ..modules.subscriptions import decode_subscription
from ..shared.windows_proxy import SystemProxy
from .strings import NOTIFY_TRANSLATIONS


class Backend(QObject):
    """Expose connection and profile state to QML."""

    statusChanged = Signal()
    statsChanged = Signal()
    serverChanged = Signal()
    # message, kind: "error" | "success" | "info"
    notify = Signal(str, str)
    modeChanged = Signal()
    pingingChanged = Signal()
    serversChanged = Signal()
    groupsChanged = Signal()
    currentGroupChanged = Signal()
    autoConnectChanged = Signal()
    autoConnectModeChanged = Signal()
    pingMethodChanged = Signal()
    pingUrlChanged = Signal()
    hotkeyChanged = Signal()
    # внутренние: доставка результатов фоновых задач в основной поток
    _pingAllDone = Signal(str, object)
    _sessionSample = Signal(int, object)
    _serverSwitchDone = Signal(int, str, bool)
    _exitIpDone = Signal(int, str)
    _verifyDone = Signal(int, str, "QVariantMap", str, bool)
    verifyChanged = Signal()
    speedtestChanged = Signal()
    _speedtestProgress = Signal(int, int, str, str, str, float)  # done, total, group ID, server ID, label, speed
    _speedtestFinished = Signal(str)
    _speedtestLiveSample = Signal(float)                 # live mbps текущего сервера (раз в ~150ms)
    _subDone = Signal(str, str, "QVariantList", bool, int, int)
    _logLine = Signal(str)                          # одна строка лога ядра (из фонового потока)
    logsChanged = Signal()
    coreInfoChanged = Signal()
    _coreCheckDone = Signal("QVariantMap")
    _coreUpdateDone = Signal(bool, str)
    appInfoChanged = Signal()
    _appCheckDone = Signal("QVariantMap")
    _appUpdateDone = Signal(bool, str)
    _appProgress = Signal(float)
    _coreProgress = Signal(float)
    appsChanged = Signal()
    _appsScanDone = Signal("QVariantList")
    rulesImported = Signal("QVariantList", str)     # (rules, format)

    def __init__(self) -> None:
        super().__init__()
        self._lang = "ru"                      # i18n: язык notify-сообщений; синкается из QML T.lang
        self._status = "disconnected"          # disconnected | connecting | connected
        self._server = ""                      # выбранный сервер (восстановится из state.json при загрузке)
        self._server_id = ""
        self._session_servers: list[dict] = []
        self._session_auto_select = False
        self._server_switch_generation = 0
        self._server_switch_pending = False
        self._queued_server_id = ""
        self._serverSwitchDone.connect(self._on_server_switch_done)
        self._ping = 0
        self._down = 0.0                       # MB за сессию (мок)
        self._up = 0.0
        self._traffic_hist_down: deque = deque(maxlen=84)  # rolling history MB/s per tick для графика
        self._traffic_hist_up: deque = deque(maxlen=84)
        for _ in range(84):
            self._traffic_hist_down.append(0.0)
            self._traffic_hist_up.append(0.0)
        self._elapsed = 0                      # секунды
        self._exit_ip = ""                     # внешний IP (мок)
        self._verify_status = "idle"           # idle | checking | match | mismatch | off | error
        self._verify_info: dict = {}           # последний результат lookup_ip_info
        self._speedtest_running = False
        self._speedtest_core: engine.Core | None = None
        self._speedtest_core_lock = threading.Lock()
        self._speedtest_done = 0               # сколько серверов уже замерили
        self._speedtest_total = 0              # сколько всего в очереди
        self._speedtest_current = ""           # имя текущего «country · city»
        self._speedtest_succeeded = 0
        self._speedtest_keys: dict[str, tuple] = {}
        self._speedtest_cancel = False
        self._speedtest_live_mbps = 0.0        # текущая скорость в реальном времени (для UI-гейджа)
        self._mode = "tun"
        self._pinging = False
        self._auto_connect = True
        self._auto_connect_mode = 0            # 0 последний · 1 быстрейший
        self._pending_autoconnect = False
        # Метод пинга: 0 = TCP handshake (default, работает без VPN), 1 = HTTP HEAD
        # (через mixed-proxy), 2 = HTTP GET (через Clash API). URL используется только
        # HTTP-методами. Persist в settings.json как pingMethod/pingUrl.
        self._ping_method = 0
        self._ping_url = "https://www.gstatic.com/generate_204"
        self._hotkey_enabled = True
        self._hk_text = "Ctrl+Alt+V"
        self._hk_mods = 3                      # MOD_ALT(1) | MOD_CONTROL(2)
        self._hk_vk = 0x56                     # 'V'
        self._hk_suspended = False
        self._currentGroup = 0
        # Минимальный дефолт — одна пустая группа «Мои сервера». Все подписки/сервера юзер добавляет сам;
        # сохраняются на диск в %LocalAppData%\Kitsune\groups.json через _save_state().
        self._groups = [
            {"id": uuid4().hex, "name": "Мои сервера", "type": "manual", "url": "",
             "updated": "—", "auto": False, "config": None,
             "servers": []},
        ]
        self._sub_requests: dict[str, tuple[str, threading.Event]] = {}
        # Загружаем сохранённое состояние, если есть. При успехе — затрёт пустой дефолт выше.
        self._load_state()

        self._core = engine.Core()
        self._awg_tunnel_name: str | None = None
        self._awg_peer = ""
        self._windows_vpn: windows_ikev2.Ikev2Session | None = None
        self._connection_generation = 0
        self._session_mode = ""
        self._session_port = engine.MIXED_PORT
        self._ready_deadline = 0.0
        self._sample_pending = False
        self._last_health_check = 0.0
        self._health_failures = 0
        self._connected_at = 0.0
        self._traffic_base: tuple[int, int] | None = None
        self._sessionSample.connect(self._on_session_sample)
        self._settings: dict = {}              # настройки маршрутизации/DNS/mux из UI
        # auto-reconnect (watchdog) — переподключиться при нештатном обрыве
        self._reconnect_enabled = True         # синкается с QML setReconnect
        self._user_disconnected = False        # юзер сам нажал disconnect → не переподключаемся
        self._reconnect_attempts = 0
        self._retry_servers: list[dict] = []
        self._retry_profile_id = ""
        self._RECONNECT_MAX = 5
        # kill-switch (Windows Firewall блок исходящего при нештатном обрыве)
        self._kill_switch = False
        self._firewall_blocked = False
        self._system_proxy = SystemProxy(engine.state_dir() / "system-proxy.json")
        # КРИТИЧНО: precautionary cleanup от возможных leftover-настроек прошлого крэша.
        # Принцип: приложение НЕ должно оставлять следов в системе после своего завершения.
        # ВАЖНО: чистим ТАРГЕТИРОВАННО — только то, что точно наше.
        try:
            if engine.is_admin():
                engine.firewall_unblock_all()
        except Exception:
            pass
        try:
            self._clean_leftover_system_proxy()
            self._clean_leftover_awg_tunnels()
        except Exception:
            pass
        self._pingAllDone.connect(self._on_ping_all)
        self._exitIpDone.connect(self._on_exit_ip)
        self._verifyDone.connect(self._on_verify_done)
        self._speedtestProgress.connect(self._on_speedtest_progress)
        self._speedtestFinished.connect(self._on_speedtest_finished)
        self._speedtestLiveSample.connect(self._on_speedtest_live_sample)
        self._subDone.connect(self._on_sub_done)
        self._log_buf: deque = deque(maxlen=2000)   # rolling-буфер строк лога
        self._logLine.connect(self._on_log_line)
        self._core_version = engine.core_version("sing-box.exe") or ""
        self._core_latest = ""                       # известный последний релиз sing-box
        self._core_release_asset = {}
        self._core_updating = False
        self._coreCheckDone.connect(self._on_core_check_done)
        self._coreUpdateDone.connect(self._on_core_update_done)
        self._app_version = engine.APP_VERSION
        self._app_latest = ""
        self._app_release_asset = {}
        self._app_updating = False
        self._app_progress = 0.0
        self._core_progress = 0.0
        self._appCheckDone.connect(self._on_app_check_done)
        self._appUpdateDone.connect(self._on_app_update_done)
        self._appProgress.connect(self._on_app_progress)
        self._coreProgress.connect(self._on_core_progress)
        # Фоновое авто-обновление подписок: один scheduler-таймер с тиком в 60 сек.
        # На каждом тике проверяет для каждой группы, пора ли её обновить (по своему
        # Profile-Update-Interval header'у с сервера ИЛИ по глобальной настройке).
        # Старт сразу после init — сами решения о refresh'ах принимает в _auto_refresh_all_subs.
        self._sub_auto_refresh = False
        self._sub_refresh_h = 12
        self._sub_auto_timer = QTimer(self)
        self._sub_auto_timer.setInterval(60_000)
        self._sub_auto_timer.timeout.connect(self._auto_refresh_all_subs)
        self._sub_auto_timer.start()
        self._app_list: list = []                    # установленные приложения с иконками (объединённое: scan + custom)
        self._scanned_apps_raw: list = []            # сырой результат последнего scanApps() (без иконок)
        self._custom_apps_raw: list = []             # пользовательские (добавленные вручную через файл-пикер)
        self._appsScanDone.connect(self._on_apps_scan_done)
        self._connect_timer = QTimer(self)
        self._connect_timer.setInterval(300)
        self._connect_timer.timeout.connect(self._poll_connect)
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.timeout.connect(self._reconnect_now)

        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_tick)

    # ---- persistent state (groups + currentGroup + server) ----
    _STATE_FILE = "groups.json"

    def _state_path(self):
        from pathlib import Path
        return engine.state_dir() / self._STATE_FILE

    def _load_state(self) -> bool:
        """Загрузить сохранённые группы/выбранный сервер. True если файл был и применился."""
        try:
            p = self._state_path()
            if not p.exists():
                return False
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return False
        if not isinstance(data, dict):
            return False
        groups = data.get("groups")
        if isinstance(groups, list) and groups:
            # на всякий случай проверим, что хотя бы одна группа имеет нужную форму
            loaded_groups = [g for g in groups if isinstance(g, dict) and g.get("name")]
            if loaded_groups:
                used_ids = set()
                for group in loaded_groups:
                    group_id = group.get("id")
                    if not isinstance(group_id, str) or not group_id or group_id in used_ids:
                        group_id = uuid4().hex
                    group["id"] = group_id
                    used_ids.add(group_id)
                self._groups = loaded_groups
        cg = data.get("currentGroup")
        if isinstance(cg, int) and 0 <= cg < len(self._groups):
            self._currentGroup = cg
        used_ids = set()
        for group in self._groups:
            items = group.get("servers")
            group["servers"] = [s for s in items if isinstance(s, dict)] if isinstance(items, list) else []
            for server in group["servers"]:
                profiles.restore_country_flag(server)
                server_id = server.get("id")
                if not isinstance(server_id, str) or not server_id or server_id in used_ids:
                    server_id = server["id"] = uuid4().hex
                used_ids.add(server_id)
        server_id = data.get("serverId")
        if isinstance(server_id, str) and server_id:
            for index, group in enumerate(self._groups):
                if any(s["id"] == server_id for s in group["servers"]):
                    self._currentGroup = index
                    self._server_id = server_id
                    break
        elif isinstance(data.get("server"), str):
            # Старые версии сохраняли только подпись. При совпадении берём первый профиль.
            legacy = next((s for s in self._cur()["servers"]
                           if self._server_label(s) == data["server"]), None)
            if legacy:
                self._server_id = legacy["id"]
        self._sync_server_selection()
        mode = data.get("mode")
        if mode in ("proxy", "tun"):
            self._mode = mode
        ac = data.get("autoConnect")
        if isinstance(ac, bool):
            self._auto_connect = ac
        acm = data.get("autoConnectMode")
        if isinstance(acm, int) and acm in (0, 1):
            self._auto_connect_mode = acm
        pm = data.get("pingMethod")
        if isinstance(pm, int) and pm in (0, 1, 2):
            self._ping_method = pm
        pu = data.get("pingUrl")
        if isinstance(pu, str) and pu.strip():
            self._ping_url = self._normalize_ping_url(pu)
        return True

    def _save_state(self) -> None:
        """Сохранить текущее состояние групп/выбранного сервера в %LocalAppData%\\Kitsune\\groups.json.
        Вызывается после каждого изменения подписок/серверов/избранного и при выходе."""
        try:
            payload = {
                "groups": self._groups,
                "currentGroup": self._currentGroup,
                "server": self._server,
                "serverId": self._server_id,
                "mode": self._mode,
                "autoConnect": self._auto_connect,
                "autoConnectMode": self._auto_connect_mode,
                "pingMethod": self._ping_method,
                "pingUrl": self._ping_url,
            }
            data = json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
            file = QSaveFile(str(self._state_path()))
            if file.open(QIODevice.OpenModeFlag.WriteOnly):
                if file.write(data) == len(data):
                    file.commit()
                else:
                    file.cancelWriting()
        except Exception:
            pass

    # ---- i18n (notify-сообщения с подстановкой args) ----
    _NOTIFY_TR = NOTIFY_TRANSLATIONS

    def _tr(self, key: str, **kwargs) -> str:
        """Перевод notify-сообщения по ключу + подстановка {args}. Fallback: ru → ключ."""
        d = self._NOTIFY_TR.get(self._lang) or self._NOTIFY_TR["ru"]
        tmpl = d.get(key) or self._NOTIFY_TR["ru"].get(key) or key
        try:
            return tmpl.format(**kwargs) if kwargs else tmpl
        except (KeyError, IndexError):
            return tmpl

    @Slot(str)
    def setLang(self, lang: str) -> None:
        """Установка языка для Backend notify-сообщений. Зовётся из QML при смене T.lang."""
        if lang in self._NOTIFY_TR:
            self._lang = lang

    # ---- properties ----
    def _get_status(self) -> str:
        return self._status

    status = Property(str, _get_status, notify=statusChanged)

    def _get_server(self) -> str:
        return self._server

    server = Property(str, _get_server, notify=serverChanged)

    def _get_server_id(self) -> str:
        return self._server_id

    serverId = Property(str, _get_server_id, notify=serverChanged)

    def _get_server_flag_code(self) -> str:
        selected = next((server for server in self._session_servers if server["id"] == self._server_id), None)
        selected = selected or self._selected_server()
        return str(selected.get("code", "")) if selected and selected.get("flag") else ""

    serverFlagCode = Property(str, _get_server_flag_code, notify=serverChanged)

    def _get_ping(self) -> int:
        return self._ping

    ping = Property(int, _get_ping, notify=statsChanged)

    def _get_down(self) -> float:
        return self._down

    down = Property(float, _get_down, notify=statsChanged)

    def _get_up(self) -> float:
        return self._up

    up = Property(float, _get_up, notify=statsChanged)

    def _get_elapsed(self) -> int:
        return self._elapsed

    elapsed = Property(int, _get_elapsed, notify=statsChanged)

    def _get_exit_ip(self) -> str:
        return self._exit_ip

    exitIp = Property(str, _get_exit_ip, notify=statsChanged)

    def _get_hist_down(self) -> list:
        return list(self._traffic_hist_down)
    def _get_hist_up(self) -> list:
        return list(self._traffic_hist_up)

    trafficHistDown = Property("QVariantList", _get_hist_down, notify=statsChanged)
    trafficHistUp   = Property("QVariantList", _get_hist_up,   notify=statsChanged)

    def _get_mode(self) -> str:
        return self._mode

    mode = Property(str, _get_mode, notify=modeChanged)

    def _get_pinging(self) -> bool:
        return self._pinging

    pinging = Property(bool, _get_pinging, notify=pingingChanged)

    def _cur(self) -> dict:
        return self._groups[self._currentGroup]

    def _get_servers(self) -> list:
        return self._cur()["servers"]

    servers = Property("QVariantList", _get_servers, notify=serversChanged)

    def _get_groups(self) -> list:
        return self._groups

    groups = Property("QVariantList", _get_groups, notify=groupsChanged)

    def _get_current_group(self) -> int:
        return self._currentGroup

    currentGroup = Property(int, _get_current_group, notify=currentGroupChanged)

    def _get_auto(self) -> bool:
        return self._auto_connect

    def _set_auto(self, v: bool) -> None:
        if v != self._auto_connect:
            self._auto_connect = v
            self.autoConnectChanged.emit()
            self._save_state()      # персист между запусками

    autoConnect = Property(bool, _get_auto, _set_auto, notify=autoConnectChanged)

    def _get_auto_mode(self) -> int:
        return self._auto_connect_mode

    def _set_auto_mode(self, v: int) -> None:
        if v != self._auto_connect_mode:
            self._auto_connect_mode = v
            self.autoConnectModeChanged.emit()
            self._save_state()      # персист между запусками

    autoConnectMode = Property(int, _get_auto_mode, _set_auto_mode, notify=autoConnectModeChanged)

    def _get_ping_method(self) -> int: return self._ping_method
    def _set_ping_method(self, v: int) -> None:
        v = int(v)
        if v not in (0, 1, 2): v = 0
        if v != self._ping_method:
            self._ping_method = v
            self.pingMethodChanged.emit()
            self._save_state()
    pingMethod = Property(int, _get_ping_method, _set_ping_method, notify=pingMethodChanged)

    def _get_ping_url(self) -> str: return self._ping_url
    def _set_ping_url(self, v: str) -> None:
        v = self._normalize_ping_url(v)
        if v != self._ping_url:
            self._ping_url = v
            self.pingUrlChanged.emit()
            self._save_state()
    pingUrl = Property(str, _get_ping_url, _set_ping_url, notify=pingUrlChanged)

    @staticmethod
    def _normalize_ping_url(value: str) -> str:
        value = (value or "").strip()
        if value.startswith("http://"):
            return "https://" + value[len("http://"):]
        return value or "https://www.gstatic.com/generate_204"

    def _get_hk_en(self) -> bool:
        return self._hotkey_enabled

    def _set_hk_en(self, v: bool) -> None:
        if v != self._hotkey_enabled:
            self._hotkey_enabled = v
            self.hotkeyChanged.emit()

    hotkeyEnabled = Property(bool, _get_hk_en, _set_hk_en, notify=hotkeyChanged)

    def _get_hk_text(self) -> str:
        return self._hk_text

    hotkeyText = Property(str, _get_hk_text, notify=hotkeyChanged)

    @Slot(str, int, int)
    def setHotkey(self, text: str, mods: int, vk: int) -> None:
        self._hk_text = text
        self._hk_mods = mods
        self._hk_vk = vk
        self.hotkeyChanged.emit()
        self.notify.emit(self._tr("hotkey", text=text), "info")

    @Slot(bool)
    def suspendHotkey(self, s: bool) -> None:
        self._hk_suspended = s
        self.hotkeyChanged.emit()

    @Slot(str)
    def applyConfig(self, snapshot: str) -> None:
        """Принять снимок настроек из QML и привести к контракту engine.gen_config."""
        try:
            s = json.loads(snapshot or "{}") or {}
        except (ValueError, TypeError):
            return
        self._settings = {
            "portMixed": s.get("portMixed"),
            "sniff": s.get("setSniff", True),
            "mux": s.get("setMux", False),
            "muxProto": s.get("muxProto", 0),
            "fakeip": s.get("setFakeIp", True),
            "dnsRemote": s.get("dnsRemote"),
            "dnsDirect": s.get("dnsDirect"),
            "rtLan": s.get("rtLan", True),
            "rtRegionDirect": s.get("rtRegionDirect", True),
            "rtAdblock": s.get("rtAdblock", False),
            "rtProxyAll": s.get("rtProxyAll", False),
            "rtFinal": s.get("rtFinal", 0),
            "routeRules": s.get("routeRules", []),
            "tunStack": s.get("tunStack", 0),
            "strictRoute": s.get("setStrictRoute", True),
            "mtu": s.get("mtu"),
            "lan": s.get("setLan", False),
            "autoFailover": s.get("setAutoFailover", False),
        }

    def _effective_port(self) -> int:
        try:
            return int(self._settings.get("portMixed") or engine.MIXED_PORT)
        except (TypeError, ValueError):
            return engine.MIXED_PORT

    # ---- actions ----
    def _can_start_network_task(self) -> bool:
        if self._firewall_blocked:
            self.notify.emit(self._tr("kscut"), "error")
            return False
        if self._speedtest_running or self._core_updating or self._app_updating:
            self.notify.emit(self._tr("networkbusy"), "info")
            return False
        return True

    @Slot()
    def toggle(self) -> None:
        if self._firewall_blocked:
            self.disconnectVpn()
        elif self._status == "disconnected":
            self._begin_connect()
        else:
            self.disconnectVpn()

    def _get_firewall_blocked(self) -> bool:
        return self._firewall_blocked

    firewallBlocked = Property(bool, _get_firewall_blocked, notify=statusChanged)

    @staticmethod
    def _server_label(server: dict) -> str:
        return f"{server.get('country', '')} · {server.get('city', '')}".strip(" ·")

    def _server_by_id(self, server_id: str) -> dict | None:
        return next((s for s in self._cur()["servers"] if s["id"] == server_id), None)

    def _selected_server(self) -> dict | None:
        return self._server_by_id(self._server_id)

    def _set_selected_server(self, server: dict | None) -> None:
        server_id = server["id"] if server else ""
        label = self._server_label(server) if server else ""
        if (self._server_id, self._server) != (server_id, label):
            self._server_id, self._server = server_id, label
            self.serverChanged.emit()

    def _sync_server_selection(self) -> None:
        if self._status == "disconnected":
            servers = self._cur()["servers"]
            self._set_selected_server(self._selected_server() or (servers[0] if servers else None))

    @Slot(bool)
    def setReconnectEnabled(self, on: bool) -> None:
        """Включить/выключить watchdog-переподключения при нештатном обрыве."""
        self._reconnect_enabled = bool(on)

    @Slot(bool)
    def setKillSwitchEnabled(self, on: bool) -> None:
        """Kill-switch: блок всего исходящего трафика через netsh при нештатном обрыве.
        Требует админ-прав. При выключении тумблера — немедленная разблокировка (если что-то висело)."""
        self._kill_switch = bool(on)
        if not on:
            self._release_firewall()
        elif not engine.is_admin():
            self.notify.emit(self._tr("ksneedadmin"), "info")

    def _valid_servers_of_group(self) -> list:
        return [s for s in self._cur()["servers"] if s.get("_valid", True)]

    @staticmethod
    def _session_only(profile: dict) -> bool:
        return (profile.get("protocol") == "ikev2" or engine.is_awg_profile(profile)
                or native_profiles.starts_tunnel(profile))

    def _active_idx_in(self, valid_list: list) -> int:
        return next((i for i, s in enumerate(valid_list) if s["id"] == self._server_id), -1)

    def _begin_connect(self, retrying: bool = False) -> None:
        if self._status != "disconnected" or not self._can_start_network_task():
            return
        if not retrying:
            self._retry_timer.stop()
            self._user_disconnected = False
            self._reconnect_attempts = 0

        if retrying:
            candidates = self._retry_servers
            active = next((s for s in candidates if s["id"] == self._retry_profile_id), None)
        else:
            candidates = self._valid_servers_of_group()
            active = self._selected_server()
        if active is None:
            active = candidates[0] if candidates else None
        if active is None or not active.get("_valid", True):
            self.notify.emit(self._tr("novalidservers"), "error")
            return
        self._set_selected_server(active)
        self._save_state()

        awg = engine.is_awg_profile(active)
        ikev2 = active.get("protocol") == "ikev2"
        mode = "awg" if awg else "ikev2" if ikev2 else self._mode
        if awg and not engine.awg_available():
            self.notify.emit(self._tr("awg_no_binary"), "error")
            return
        if (mode in ("awg", "tun") or self._kill_switch) and not engine.is_admin():
            reason = "awg_needs_admin" if awg else ("tunneedadmin" if mode == "tun" else "ksneedadmin")
            self.notify.emit(self._tr(reason), "info")
            if "--no-elevate" in sys.argv:
                return
            self._relaunch_as_admin()
            return

        credentials = None
        if active.get("openvpnAskCredentials"):
            if retrying:
                self.notify.emit(self._tr("openvpn_connect_again"), "info")
                return
            credentials = self._request_openvpn_credentials()
            if credentials is None:
                return

        self._connection_generation += 1
        self._session_mode = mode
        self._session_port = self._effective_port()
        self._set_status("connecting")
        self._sample_pending = False
        self._last_health_check = 0.0
        self._health_failures = 0
        if ikev2:
            try:
                self._windows_vpn = windows_ikev2.Ikev2Session(active["address"], allow_prompt=not retrying)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                self._connect_failed(self._tr("coreerror", err=str(exc)[:120]))
                return
            self._set_session_servers([active])
        elif awg:
            name = engine.awg_tunnel_name(active)
            try:
                config = engine.gen_awg_conf(active)
                ok, message = engine.awg_install_tunnel(config, name, on_log=self._logLine.emit)
            except (OSError, ValueError, TypeError) as exc:
                ok, message = False, str(exc)
            if not ok:
                self._connect_failed(self._tr("awg_install_fail", err=message[:120]))
                return
            self._awg_tunnel_name = name
            self._awg_peer = active.get("peerKey", "")
            self._set_session_servers([active])
        else:
            standalone = self._session_only(active)
            servers = [active] if standalone else [server for server in candidates if not self._session_only(server)]
            active_idx = self._active_idx_in(servers)
            settings = {**self._settings, "portMixed": self._session_port,
                        "tun": mode == "tun", "activeIdx": active_idx}
            if not 1 <= self._session_port <= 65535:
                self._connect_failed(self._tr("coreerror", err="Invalid proxy port"))
                return
            if engine.port_listening(self._session_port):
                self._connect_failed(self._tr("portbusy", port=self._session_port))
                return
            try:
                runtime_servers = servers
                if credentials:
                    options = {**active["nativeOptions"], "username": credentials[0], "password": credentials[1]}
                    runtime_servers = [{**active, "nativeOptions": options}]
                    settings["_ephemeral_config"] = True
                self._core.start(runtime_servers, settings, on_log=self._logLine.emit)
            except Exception as exc:
                self._connect_failed(self._tr("coreerror", err=str(exc)[:120]))
                return
            self._set_session_servers(servers, auto_select=bool(settings.get("autoFailover")))
        timeout = 90 if ikev2 and not retrying else 45 if self._session_only(active) else 16
        self._ready_deadline = time.monotonic() + timeout
        self.notify.emit(self._tr("connchecking"), "info")
        self._connect_timer.start()
        self._poll_connect()

    def _relaunch_as_admin(self) -> None:
        """Перезапуск процесса с правами администратора (через ShellExecute 'runas')."""
        try:
            self._core.stop()
            self._set_system_proxy(False)
        except Exception:
            pass
        try:
            # --elevated: чтобы повышенный инстанс не упёрся в single-instance guard
            extra = [flag for flag in ("--elevated", "--connect-after-elevation") if flag not in sys.argv]
            if getattr(sys, "frozen", False):           # собранный exe (PyInstaller)
                exe = sys.executable
                params = subprocess.list2cmdline(sys.argv[1:] + extra)
                workdir = os.path.dirname(sys.executable)
            else:                                        # запуск через интерпретатор
                exe = sys.executable
                script = os.path.abspath(sys.argv[0])
                params = subprocess.list2cmdline([script] + sys.argv[1:] + extra)
                workdir = os.path.dirname(script)
            r = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, workdir, 1)
            if int(r) > 32:
                QApplication.instance().quit()           # успешно — закрываем неэлевейтнутый инстанс
            else:
                self.notify.emit(self._tr("uacrefused"), "error")
        except Exception as e:
            self.notify.emit(self._tr("elevatefail", err=str(e)[:60]), "error")

    def _poll_connect(self) -> None:
        if self._status != "connecting":
            return
        dial_code = self._windows_vpn.result() if self._windows_vpn else None
        if dial_code not in (0, None):
            message = (self._tr("ikev2_prompt_required") if dial_code == windows_ikev2.ERROR_INTERACTIVE_MODE
                       else self._tr("ikev2_dial_failed", code=dial_code))
            self._connect_failed(message)
        elif not self._windows_vpn and not self._awg_tunnel_name and not self._core.running():
            self._connect_failed(self._tr("corestopped"))
        elif time.monotonic() >= self._ready_deadline:
            self._connect_failed(self._tr("conntimeout"))
        elif time.monotonic() - self._last_health_check >= 1:
            self._queue_session_sample(check_health=True)

    def _clean_leftover_awg_tunnels(self) -> None:
        """При старте Backend: ищем все осиротевшие AmneziaWGTunnel$kitsune_* сервисы
        от прошлого запуска (crash, killed Kitsune, system shutdown без disconnect) и
        удаляем их. Иначе после reboot эти tunnel'и поднимаются сами (startup type Auto)
        и юзер получает IP сервера без работающего Kitsune. См. memory feedback_kitsune_workflow.md
        раздел «не оставлять persistent system state» — incident 2026-06-29."""
        if not engine.is_admin():
            return       # для sc delete нужен admin — но и tunnel был установлен от admin'а
        try:
            for name in engine.awg_list_kitsune_tunnels():
                engine.awg_force_remove_tunnel(name)
        except Exception:
            pass

    def _clean_leftover_system_proxy(self) -> None:
        self._system_proxy.restore()

    def _set_system_proxy(self, enable: bool, port: int = engine.MIXED_PORT) -> bool:
        try:
            if enable:
                self._system_proxy.enable(port)
            else:
                self._system_proxy.restore()
            return True
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self._logLine.emit(f"[system proxy] {exc}")
            return False

    @Slot()
    def connectVpn(self) -> None:
        if self._status == "disconnected" and not self._firewall_blocked:
            self._begin_connect()

    @Slot()
    def disconnectVpn(self) -> None:
        self._pending_autoconnect = False
        self._user_disconnected = True
        self._disconnect()

    def _clear_server_session(self) -> None:
        self._session_servers = []
        self._session_auto_select = False
        self._server_switch_generation += 1
        self._server_switch_pending = False
        self._queued_server_id = ""

    def _set_session_servers(self, servers: list[dict], *, auto_select: bool = False) -> None:
        self._clear_server_session()
        self._session_servers = [dict(s) for s in servers]
        self._session_auto_select = auto_select and len(servers) > 1

    def _set_auto_session_member(self, tag: str) -> None:
        if self._session_auto_select:
            for index, server in enumerate(self._session_servers):
                if engine.server_tag(index) == tag:
                    self._set_selected_server(server)
                    break

    @Slot(str)
    def selectServer(self, server_id: str) -> None:
        server = self._server_by_id(server_id)
        if not server or self._status == "connecting":
            return
        if self._status == "disconnected":
            if server_id != self._server_id:
                self._retry_timer.stop()
            self._set_selected_server(server)
            self._save_state()
            return
        if not server.get("_valid", True):
            self.notify.emit(self._tr("switchfailed", name=self._server_label(server)), "error")
            return
        if self._server_switch_pending:
            self._queued_server_id = server_id
            return

        # Индекс srv-N определяется порядком при запуске ядра. Список в UI меняется при обновлении подписки.
        idx = next((i for i, member in enumerate(self._session_servers)
                    if member["id"] == server_id and self._dedup_key(member) == self._dedup_key(server)), -1)
        disable_auto = self._session_auto_select and not self._settings.get("autoFailover")
        if idx >= 0 and server_id == self._server_id and not disable_auto:
            return
        if self._session_auto_select and idx >= 0 and not disable_auto:
            self.notify.emit(self._tr("switchauto"), "info")
            return
        control = self._core.control
        if control is None or idx < 0 or len(self._session_servers) < 2 or disable_auto:
            self.notify.emit(self._tr("reconnectingto", name=self._server_label(server)), "info")
            self._disconnect()
            self._set_selected_server(server)
            self._save_state()
            self._begin_connect()
            return

        self._server_switch_pending = True
        generation = self._server_switch_generation
        target = engine.server_tag(idx)

        def work() -> None:
            self._serverSwitchDone.emit(generation, server_id, control.select(target))

        threading.Thread(target=work, daemon=True).start()

    @Slot(int, str, bool)
    def _on_server_switch_done(self, generation: int, server_id: str, ok: bool) -> None:
        if generation != self._server_switch_generation or not self._server_switch_pending:
            return
        self._server_switch_pending = False
        member = next(s for s in self._session_servers if s["id"] == server_id)
        if ok:
            self._set_selected_server(member)
            self._save_state()
            self.notify.emit(self._tr("switched", name=self._server), "success")
            self._refresh_active_ping()
        else:
            self.notify.emit(self._tr("switchfailed", name=self._server_label(member)), "error")
        queued, self._queued_server_id = self._queued_server_id, ""
        if queued:
            self.selectServer(queued)

    @Slot()
    def selectBest(self) -> None:
        """Multi-criteria best-server picker:
          - валидные сервера (_valid != False) с реальным ping (>0)
          - если есть свежий (≤7 дней) speedMbps замер → effective_score = ping − speedMbps*10
          - иначе → effective_score = ping + 20 (штраф за отсутствие данных о скорости)
          - tie-breaker: меньшее ping
        Результат: 5 MB/s + 80 ping выигрывает у 0 MB/s + 30 ping; измеренный сервер
        выигрывает у непомеренного при равном ping."""
        servers = self._cur()["servers"]
        if not servers:
            return
        now = time.time()
        FRESH = 7 * 24 * 3600
        candidates = [s for s in servers
                      if s.get("_valid", True) and (s.get("ping") or 0) > 0]
        if not candidates:
            return

        def score(s: dict) -> tuple[float, int]:
            ping = int(s.get("ping") or 9999)
            speed = float(s.get("speedMbps") or 0)
            age = now - float(s.get("speedAt") or 0)
            if speed > 0 and age <= FRESH:
                eff = ping - speed * 10.0
            else:
                eff = ping + 20.0
            return (eff, ping)

        best = min(candidates, key=score)
        if self._status != "disconnected":
            self.selectServer(best["id"])
            return
        self._set_selected_server(best)
        # Локализованное уведомление: показываем как ping, так и speed (если был)
        speed = float(best.get("speedMbps") or 0)
        age_days = (now - float(best.get("speedAt") or 0)) / 86400 if best.get("speedAt") else 999
        if speed > 0 and age_days <= 7:
            self.notify.emit(self._tr("bestserver_full", name=self._server,
                                       ping=best['ping'], speed=round(speed, 1)), "success")
        else:
            self.notify.emit(self._tr("bestserver", name=self._server, ping=best['ping']), "success")
        self._save_state()

    @Slot()
    def simulateError(self) -> None:
        """Только для прототипа: показать, как всплывает ошибка."""
        self.disconnectVpn()
        self.notify.emit(self._tr("demoerror"), "error")

    @Slot(str)
    def setMode(self, m: str) -> None:
        if m not in ("proxy", "tun") or m == self._mode:
            return
        self._mode = m
        self._retry_timer.stop()
        self._save_state()        # запоминаем выбор между запусками
        self.modeChanged.emit()
        if m == "tun" and not engine.is_admin():
            self.notify.emit(self._tr("mode.tunneedadmin"), "info")
        else:
            self.notify.emit(self._tr("mode.tun" if m == "tun" else "mode.proxy"), "info")
        # если уже подключены — переподнимаем ядро с новым inbound (proxy↔tun)
        if self._status in ("connected", "connecting") and self._session_mode not in ("awg", "ikev2"):
            self._disconnect()
            self._begin_connect()

    @Slot()
    def pingAll(self) -> None:
        """Измерить задержки для снимка текущей группы в фоновом потоке."""
        if self._pinging:
            return
        self._pinging = True
        self.pingingChanged.emit()
        group = self._cur()
        group_id = group["id"]
        servers = [dict(s) for s in group["servers"] if s.get("_valid", True) and not self._session_only(s)]

        url = self._ping_url
        def work() -> None:
            try:
                results = engine.honest_ping_batch(servers, url=url, timeout_ms=3500, settle=1.5)
                samples = {s["id"]: (s, ms) for s, ms in zip(servers, results)}
            except Exception:
                samples = {}
            self._pingAllDone.emit(group_id, samples)

        threading.Thread(target=work, daemon=True).start()

    @Slot(str, object)
    def _on_ping_all(self, group_id: str, samples: dict) -> None:
        gi = self._group_index(group_id)
        if gi >= 0 and samples:
            g = dict(self._groups[gi])
            new = []
            for server in g["servers"]:
                sample = samples.get(server["id"])
                if sample:
                    old_server, ms = sample
                    if all(server.get(key) == old_server.get(key) for key in self._PROFILE_KEYS):
                        server = {**server, "ping": int(ms) if ms is not None else -1}
                new.append(server)
            g["servers"] = new
            self._groups = self._groups[:gi] + [g] + self._groups[gi + 1:]
            self.groupsChanged.emit()
            if gi == self._currentGroup:
                self.serversChanged.emit()
        self._pinging = False
        self.pingingChanged.emit()
        # автоподключение после первого пинга на старте
        if self._pending_autoconnect:
            if gi != self._currentGroup:
                self.pingAll()
                return
            self._pending_autoconnect = False
            if self._auto_connect_mode == 1:
                self.selectBest()          # к быстрейшему по свежему пингу
            srv = self._selected_server()
            if self._status == "disconnected" and srv and srv.get("address"):
                self.toggle()              # подключиться (только если профиль рабочий)

    @Slot()
    def startup(self, force_connect: bool = False) -> None:
        """Запуск приложения: сразу пингуем сервера, затем (опционально) автоподключение."""
        auto_connect = self._auto_connect and self._status == "disconnected" and bool(self._cur()["servers"])
        self._pending_autoconnect = auto_connect and self._auto_connect_mode == 1 and not force_connect
        if force_connect or (auto_connect and not self._pending_autoconnect):
            self._begin_connect()
        self.pingAll()
        # отложенный стартовый refresh подписок — даём UI ~30 сек подняться, потом тянем свежие
        if self._sub_auto_refresh:
            QTimer.singleShot(30_000, self._auto_refresh_all_subs)

    def _refresh_active_ping(self) -> None:
        self._queue_session_sample(check_health=True)

    def _refresh_exit_ip(self) -> None:
        generation = self._connection_generation
        port = self._session_port
        if self._session_mode in ("awg", "ikev2"):
            return

        def work() -> None:
            ip = engine.exit_ip(port)
            if ip:
                self._exitIpDone.emit(generation, ip)
        threading.Thread(target=work, daemon=True).start()

    @Slot(int, str)
    def _on_exit_ip(self, generation: int, ip: str) -> None:
        if generation == self._connection_generation and self._status == "connected":
            self._exit_ip = ip
            self.statsChanged.emit()

    # ---- sanity-check «реально под VPN?» ----
    def _get_verify_status(self) -> str: return self._verify_status
    def _get_verify_ip(self) -> str: return str(self._verify_info.get("ip") or "")
    def _get_verify_country(self) -> str: return str(self._verify_info.get("country") or "")
    def _get_verify_country_code(self) -> str: return str(self._verify_info.get("country_code") or "")
    def _get_verify_city(self) -> str: return str(self._verify_info.get("city") or "")
    def _get_verify_org(self) -> str: return str(self._verify_info.get("org") or "")

    verifyStatus      = Property(str, _get_verify_status, notify=verifyChanged)
    verifyIp          = Property(str, _get_verify_ip, notify=verifyChanged)
    verifyCountry     = Property(str, _get_verify_country, notify=verifyChanged)
    verifyCountryCode = Property(str, _get_verify_country_code, notify=verifyChanged)
    verifyCity        = Property(str, _get_verify_city, notify=verifyChanged)
    verifyOrg         = Property(str, _get_verify_org, notify=verifyChanged)

    def _expected_country_code(self) -> str:
        """Код страны выбранного сервера — для сравнения с фактическим exit-IP."""
        profiles = self._session_servers if self._status == "connected" else self._cur()["servers"]
        server = next((s for s in profiles if s["id"] == self._server_id), {})
        return str(server.get("code") or "").upper() if server.get("flag") else ""

    @Slot()
    def verifyVpn(self) -> None:
        """Check the observed exit country for the current connection."""
        self._verify_status = "checking"
        self.verifyChanged.emit()
        port = self._session_port if self._status == "connected" and self._session_mode not in ("awg", "ikev2") else None
        expected = self._expected_country_code()
        was_connected = self._status == "connected"
        generation, server_id = self._connection_generation, self._server_id

        sig = self._verifyDone
        def work() -> None:
            info = engine.lookup_ip_info(port=port)
            sig.emit(generation, server_id, info or {}, expected, was_connected)

        threading.Thread(target=work, daemon=True).start()

    @Slot(int, str, "QVariantMap", str, bool)
    def _on_verify_done(self, generation: int, server_id: str, info: dict, expected_code: str,
                        was_connected: bool) -> None:
        if generation != self._connection_generation:
            return
        if server_id != self._server_id:
            self._verify_status = "idle"
            self.verifyChanged.emit()
            return
        self._verify_info = info or {}
        if not info:
            self._verify_status = "error"
        elif not was_connected:
            self._verify_status = "off"          # не подключались — это наш реальный IP, VPN не активен
        else:
            actual = (info.get("country_code") or "").upper()
            if actual and expected_code:
                self._verify_status = "match" if actual == expected_code else "mismatch"
            else:
                self._verify_status = "unknown"
        self.verifyChanged.emit()

    # ---- speedtest ----
    def _get_speedtest_running(self) -> bool: return self._speedtest_running
    def _get_speedtest_done(self) -> int: return self._speedtest_done
    def _get_speedtest_total(self) -> int: return self._speedtest_total
    def _get_speedtest_current(self) -> str: return self._speedtest_current
    def _get_speedtest_progress(self) -> float:
        if self._speedtest_total <= 0:
            return 0.0
        return self._speedtest_done / self._speedtest_total
    def _get_speedtest_live(self) -> float:
        return self._speedtest_live_mbps

    speedtestRunning  = Property(bool,  _get_speedtest_running,  notify=speedtestChanged)
    speedtestDone     = Property(int,   _get_speedtest_done,     notify=speedtestChanged)
    speedtestTotal    = Property(int,   _get_speedtest_total,    notify=speedtestChanged)
    speedtestCurrent  = Property(str,   _get_speedtest_current,  notify=speedtestChanged)
    speedtestProgress = Property(float, _get_speedtest_progress, notify=speedtestChanged)
    speedtestLiveMbps = Property(float, _get_speedtest_live,     notify=speedtestChanged)

    @Slot(float)
    def _on_speedtest_live_sample(self, mbps: float) -> None:
        self._speedtest_live_mbps = max(0.0, float(mbps))
        self.speedtestChanged.emit()

    @Slot()
    def cancelSpeedtest(self) -> None:
        self._speedtest_cancel = True

    def _stop_speedtest_on_exit(self) -> None:
        self._speedtest_cancel = True
        with self._speedtest_core_lock:
            if self._speedtest_core is not None:
                try:
                    self._speedtest_core.stop()
                finally:
                    self._speedtest_core = None

    @Slot()
    def speedtestAll(self) -> None:
        """Измерить скорость через временный sing-box с отдельным портом и селектором."""
        if self._status != "disconnected":
            self.notify.emit(self._tr("disconnectfirst"), "error")
            return
        if not self._can_start_network_task():
            return
        servers = [dict(s) for s in self._cur()["servers"]
                   if s.get("_valid", True) and not self._session_only(s)]
        if not servers:
            self.notify.emit(self._tr("novalidservers"), "error")
            return

        self._speedtest_running = True
        self._speedtest_cancel = False
        self._speedtest_succeeded = 0
        self._speedtest_keys = {server["id"]: self._dedup_key(server) for server in servers}
        self._speedtest_done = 0
        self._speedtest_total = len(servers)
        self._speedtest_current = ""
        self.speedtestChanged.emit()
        self.notify.emit(self._tr("stsstart", n=len(servers)), "info")
        group_id = self._cur()["id"]
        settings = {"dnsRemote": self._settings.get("dnsRemote"),
                    "dnsDirect": self._settings.get("dnsDirect"),
                    "rtLan": False, "rtRegionDirect": False, "rtProxyAll": True}

        def work() -> None:
            core = engine.Core()
            error = ""
            try:
                port = engine._free_loopback_port()
                with self._speedtest_core_lock:
                    if self._speedtest_cancel:
                        return
                    self._speedtest_core = core
                    core.start(servers, {**settings, "portMixed": port})
                    control = core.control
                for _ in range(40):
                    if self._speedtest_cancel:
                        return
                    if not core.running():
                        raise RuntimeError("sing-box exited")
                    if engine.port_listening(port) and control.traffic() is not None:
                        break
                    time.sleep(0.1)
                else:
                    raise TimeoutError("sing-box startup timed out")

                for index, server in enumerate(servers):
                    if self._speedtest_cancel:
                        break
                    self._speedtestLiveSample.emit(0.0)
                    result = None
                    if len(servers) == 1 or control.select(engine.server_tag(index)):
                        result = engine.speedtest_via_proxy(port, on_sample=self._speedtestLiveSample.emit)
                    if self._speedtest_cancel:
                        break
                    mbps = float(result["mbps"]) if result else -1.0
                    self._speedtestProgress.emit(index + 1, len(servers), group_id, server["id"],
                                                 self._server_label(server), mbps)
            except (OSError, ValueError, RuntimeError) as exc:
                error = str(exc)[:120]
            finally:
                try:
                    with self._speedtest_core_lock:
                        if self._speedtest_core is core:
                            try:
                                core.stop()
                            finally:
                                self._speedtest_core = None
                finally:
                    self._speedtestLiveSample.emit(0.0)
                    self._speedtestFinished.emit(error)

        threading.Thread(target=work, daemon=True).start()

    @Slot(int, int, str, str, str, float)
    def _on_speedtest_progress(self, done: int, total: int, group_id: str,
                               server_id: str, name: str, mbps: float) -> None:
        index = self._group_index(group_id)
        if index >= 0 and mbps >= 0:
            group = self._groups[index]
            for server in group["servers"]:
                if server["id"] == server_id and self._dedup_key(server) == self._speedtest_keys.get(server_id):
                    server["speedMbps"] = mbps
                    server["speedAt"] = time.time()
                    break
            self.groupsChanged.emit()
            if index == self._currentGroup:
                self.serversChanged.emit()
        if mbps >= 0:
            self._speedtest_succeeded += 1
        self._speedtest_done = done
        self._speedtest_total = total
        self._speedtest_current = name
        self.speedtestChanged.emit()

    @Slot(str)
    def _on_speedtest_finished(self, error: str) -> None:
        cancelled = self._speedtest_cancel
        self._speedtest_running = False
        self._speedtest_cancel = False
        self._speedtest_keys.clear()
        self.speedtestChanged.emit()
        self._save_state()
        if cancelled:
            self.notify.emit(self._tr("stscancelled"), "info")
        elif error:
            self.notify.emit(self._tr("stsfailed", err=error), "error")
        elif not self._speedtest_succeeded:
            self.notify.emit(self._tr("stsnoresults"), "error")
        else:
            self.notify.emit(self._tr("stsdone"), "success")

    @Slot(str)
    def _on_log_line(self, line: str) -> None:
        """Принять строку лога ядра в основной поток (через Signal _logLine)."""
        self._log_buf.append(line)
        self.logsChanged.emit()

    def _get_logs_text(self) -> str:
        return "\n".join(self._log_buf)

    def _get_log_lines(self) -> list:
        return list(self._log_buf)

    logsText = Property(str, _get_logs_text, notify=logsChanged)
    logLines = Property("QVariantList", _get_log_lines, notify=logsChanged)

    @Slot()
    def clearLogs(self) -> None:
        self._log_buf.clear()
        self.logsChanged.emit()

    @Slot()
    def copyLogs(self) -> None:
        """Копирует весь буфер логов в clipboard + показывает notify. Удобно для отправки
        в TG-канал поддержки одним движением (вместо select-all → ctrl-c)."""
        try:
            from PySide6.QtGui import QGuiApplication
            cb = QGuiApplication.clipboard()
            if cb is not None:
                cb.setText(self._get_logs_text())
                self.notify.emit(self._tr("log_copied"), "success")
        except Exception:
            pass

    @Slot(result=str)
    def exportLogs(self) -> str:
        """Сохраняет лог в файл в Downloads. Возвращает абсолютный путь или пустую строку."""
        try:
            from pathlib import Path
            d = Path.home() / "Downloads"
            d.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            p = d / f"kitsune_log_{ts}.txt"
            p.write_text(self._get_logs_text(), encoding="utf-8")
            self.notify.emit(self._tr("log_saved", path=str(p)), "success")
            return str(p)
        except Exception:
            return ""

    # ---- авто-обновление ядра sing-box ----
    def _get_core_version(self) -> str: return self._core_version
    def _get_core_latest(self) -> str:  return self._core_latest
    def _get_core_updating(self) -> bool: return self._core_updating
    def _get_core_has_update(self) -> bool:
        return engine.newer_release(self._core_latest, self._core_version)

    coreVersion          = Property(str,  _get_core_version, notify=coreInfoChanged)
    coreLatest           = Property(str,  _get_core_latest,  notify=coreInfoChanged)
    coreUpdateAvailable  = Property(bool, _get_core_has_update, notify=coreInfoChanged)
    coreUpdating         = Property(bool, _get_core_updating, notify=coreInfoChanged)

    @Slot()
    def checkCoreUpdate(self) -> None:
        """ТИХАЯ проверка обновлений (используется при автозапуске): уведомление только при находке апдейта."""
        self._next_check_silent = True
        self._launch_core_check()

    @Slot()
    def checkCoreUpdateForce(self) -> None:
        """Ручная проверка из UI: уведомление в обе стороны (есть/нет апдейта)."""
        self._next_check_silent = False
        self._launch_core_check()

    def _launch_core_check(self) -> None:
        def work() -> None:
            sb = engine.latest_singbox_release()
            self._coreCheckDone.emit(sb or {})
        threading.Thread(target=work, daemon=True).start()

    @Slot("QVariantMap")
    def _on_core_check_done(self, d: dict) -> None:
        sb_tag = d.get("tag", "")
        self._core_latest = sb_tag
        self._core_release_asset = d
        self.coreInfoChanged.emit()
        if self._get_core_has_update():
            # мягкое предложение — обычный info-тост, не блокирует
            self.notify.emit(self._tr("coreavail", tag=sb_tag), "info")
        elif not getattr(self, "_next_check_silent", True):
            if d:
                self.notify.emit(self._tr("coreuptodate", ver=(self._core_version or "—")), "success")
            else:
                self.notify.emit(self._tr("norelease"), "error")

    @Slot()
    def updateCore(self) -> None:
        """Скачать и установить последний sing-box.exe (только если соединение отключено)."""
        if self._core_updating or self._app_updating or not self._can_start_network_task():
            return
        if self._status != "disconnected":
            self.notify.emit(self._tr("disconnectfirst"), "error")
            return
        asset = getattr(self, "_core_release_asset", {})
        if not asset or not self._get_core_has_update():
            self.notify.emit(self._tr("norelease"), "error")
            return
        self._core_updating = True
        self._core_progress = 0.0
        self.coreInfoChanged.emit()
        self.notify.emit(self._tr("coreloading"), "info")

        sig = self._coreProgress
        def progress(read: int, total: int) -> None:
            if total > 0:
                sig.emit(read / total)

        def work() -> None:
            ok, msg = engine.install_core_update(asset, on_progress=progress)
            self._coreUpdateDone.emit(ok, msg)

        threading.Thread(target=work, daemon=True).start()

    @Slot(bool, str)
    def _on_core_update_done(self, ok: bool, msg: str) -> None:
        self._core_updating = False
        if ok:
            self._core_version = msg
            self.notify.emit(self._tr("coreupdated", ver=self._core_version), "success")
        else:
            self.notify.emit(self._tr("coreupdfail", err=msg), "error")
        self.coreInfoChanged.emit()

    # ---- авто-обновление самого приложения Kitsune ----
    def _get_app_version(self) -> str: return self._app_version
    def _get_app_latest(self) -> str:  return self._app_latest
    def _get_app_updating(self) -> bool: return self._app_updating
    def _get_app_has_update(self) -> bool:
        return engine.newer_release(self._app_latest, self._app_version)

    def _get_app_progress(self) -> float: return self._app_progress
    def _get_core_progress(self) -> float: return self._core_progress

    appVersion          = Property(str,  _get_app_version, notify=appInfoChanged)
    appLatest           = Property(str,  _get_app_latest,  notify=appInfoChanged)
    appUpdateAvailable  = Property(bool, _get_app_has_update, notify=appInfoChanged)
    appUpdating         = Property(bool, _get_app_updating, notify=appInfoChanged)
    appUpdateProgress   = Property(float, _get_app_progress, notify=appInfoChanged)
    coreUpdateProgress  = Property(float, _get_core_progress, notify=coreInfoChanged)

    @Slot(float)
    def _on_app_progress(self, p: float) -> None:
        self._app_progress = max(0.0, min(1.0, p))
        self.appInfoChanged.emit()

    @Slot(float)
    def _on_core_progress(self, p: float) -> None:
        self._core_progress = max(0.0, min(1.0, p))
        self.coreInfoChanged.emit()

    @Slot()
    def checkAppUpdate(self) -> None:
        """Тихая проверка обновлений приложения (на старте): тост только при находке."""
        self._next_app_check_silent = True
        self._launch_app_check()

    @Slot()
    def checkAppUpdateForce(self) -> None:
        """Ручная проверка из UI: тост в обе стороны (есть/нет апдейта)."""
        self._next_app_check_silent = False
        self._launch_app_check()

    def _launch_app_check(self) -> None:
        def work() -> None:
            rel = engine.latest_kitsune_release()
            self._appCheckDone.emit(rel or {})
        threading.Thread(target=work, daemon=True).start()

    @Slot("QVariantMap")
    def _on_app_check_done(self, d: dict) -> None:
        tag = d.get("tag", "").removeprefix("v")
        self._app_latest = tag
        self._app_release_asset = d
        self.appInfoChanged.emit()
        if self._get_app_has_update():
            self.notify.emit(self._tr("appavail", tag=tag), "info")
        elif not getattr(self, "_next_app_check_silent", True):
            if d:
                self.notify.emit(self._tr("appuptodate", ver=(self._app_version or "—")), "success")
            else:
                self.notify.emit(self._tr("norelease"), "error")

    @Slot()
    def updateApp(self) -> None:
        """Скачать и запустить новый KitsuneSetup.exe (требует disconnect, как и core-update)."""
        if self._app_updating or self._core_updating or not self._can_start_network_task():
            return
        if self._status != "disconnected":
            self.notify.emit(self._tr("disconnectfirst"), "error")
            return
        asset = getattr(self, "_app_release_asset", {})
        if not asset or not self._get_app_has_update():
            self.notify.emit(self._tr("norelease"), "error")
            return
        self._app_updating = True
        self._app_progress = 0.0
        self.appInfoChanged.emit()
        self.notify.emit(self._tr("apploading"), "info")

        sig = self._appProgress
        def progress(read: int, total: int) -> None:
            if total > 0:
                sig.emit(read / total)

        def work() -> None:
            ok, msg = engine.download_and_run_installer(asset, on_progress=progress)
            self._appUpdateDone.emit(ok, msg)

        threading.Thread(target=work, daemon=True).start()

    @Slot(bool, str)
    def _on_app_update_done(self, ok: bool, msg: str) -> None:
        if ok:
            # installer запущен — корректно завершаемся, чтобы он мог заменить файлы
            self.notify.emit(self._tr("appupdating"), "success")
            QTimer.singleShot(800, QApplication.instance().quit)
        else:
            self._app_updating = False
            self.appInfoChanged.emit()
            self.notify.emit(self._tr("appupdfail", err=msg), "error")

    @Slot(str)
    def openUrl(self, url: str) -> None:
        """Открыть внешнюю ссылку в системном браузере."""
        try:
            os.startfile(url)
        except Exception:
            pass

    # ---- автозапуск с системой (HKCU\Software\Microsoft\Windows\CurrentVersion\Run) ----
    _AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    _AUTOSTART_VAL = "Kitsune"

    def _autostart_command(self) -> str:
        """Строка для записи в реестр: запуск собранного exe либо python+script с правильными кавычками."""
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'
        script = os.path.abspath(sys.argv[0])
        return f'"{sys.executable}" "{script}"'

    @Slot(bool)
    def setAutostart(self, on: bool) -> None:
        """Прописать/убрать запись в HKCU Run для автозапуска при входе в Windows."""
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._AUTOSTART_KEY,
                                 0, winreg.KEY_SET_VALUE)
            if on:
                winreg.SetValueEx(key, self._AUTOSTART_VAL, 0, winreg.REG_SZ,
                                  self._autostart_command())
                self.notify.emit(self._tr("autostarton"), "success")
            else:
                try:
                    winreg.DeleteValue(key, self._AUTOSTART_VAL)
                except FileNotFoundError:
                    pass
                self.notify.emit(self._tr("autostartoff"), "info")
            winreg.CloseKey(key)
        except Exception as e:
            self.notify.emit(self._tr("autostartfail", err=str(e)[:80]), "error")

    @Slot(result=bool)
    def isAutostartEnabled(self) -> bool:
        """Проверить, прописан ли наш автозапуск (для синка QML-тумблера на старте)."""
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._AUTOSTART_KEY,
                                 0, winreg.KEY_READ)
            try:
                val, _ = winreg.QueryValueEx(key, self._AUTOSTART_VAL)
                return bool(val)
            except FileNotFoundError:
                return False
            finally:
                winreg.CloseKey(key)
        except Exception:
            return False

    # ---- per-app: сканер установленных приложений + извлечение иконок ----
    def _get_app_list(self) -> list:
        return self._app_list

    appList = Property("QVariantList", _get_app_list, notify=appsChanged)

    @Slot()
    def scanApps(self) -> None:
        """Асинхронно сканировать установленные приложения (Start Menu .lnk → exe)."""
        def work() -> None:
            self._appsScanDone.emit(engine.scan_apps_raw())
        threading.Thread(target=work, daemon=True).start()

    # ---- импорт правил маршрутизации из других клиентов ----
    @Slot(str, result=int)
    def importRulesText(self, text: str) -> int:
        """Парсит вставленный текст (sing-box JSON / Clash YAML) → эмитит rulesImported.
        Возвращает количество найденных правил (0 если формат не распознан)."""
        d = engine.parse_imported_rules(text or "")
        fmt = d.get("format", "unknown")
        rules = d.get("rules", [])
        if fmt == "unknown" or not rules:
            self.notify.emit(self._tr("fmtunknown"), "error")
            return 0
        self.rulesImported.emit(rules, fmt)
        self.notify.emit(self._tr("rulesimp", n=len(rules), fmt=fmt), "success")
        return len(rules)

    @Slot(result=int)
    def importRulesFromClipboard(self) -> int:
        return self.importRulesText(QApplication.clipboard().text())

    @Slot("QVariantList")
    def _on_apps_scan_done(self, raw: list) -> None:
        """Сырой результат сканирования сохраняем + пересобираем итоговый appList (scan ∪ custom)."""
        self._scanned_apps_raw = list(raw or [])
        self._rebuild_app_list()

    def _rebuild_app_list(self) -> None:
        """Объединяет scanned + custom, извлекает иконки в main-thread через QFileIconProvider.
        Custom-записи помечены `custom: True` и идут в начале списка."""
        import hashlib
        from pathlib import Path
        icon_dir = Path(tempfile.gettempdir()) / "kitsune_icons"
        try:
            icon_dir.mkdir(exist_ok=True)
        except Exception:
            pass
        provider = QFileIconProvider()
        seen: set = set()
        full: list = []

        def make_entry(app: dict, custom: bool) -> dict | None:
            exe = (app.get("exe") or "").strip()
            if not exe:
                return None
            key = os.path.basename(exe).lower()
            if key in seen:
                return None
            seen.add(key)
            icon_url = ""
            try:
                info = QFileInfo(exe)
                ic = provider.icon(info)
                pix = ic.pixmap(32, 32)
                if not pix.isNull():
                    h = hashlib.md5(exe.encode("utf-8", "ignore")).hexdigest()[:16]
                    png = icon_dir / (h + ".png")
                    if pix.save(str(png), "PNG"):
                        icon_url = "file:///" + str(png).replace("\\", "/")
            except Exception:
                pass
            return {
                "name": (app.get("name") or "").strip() or os.path.splitext(os.path.basename(exe))[0],
                "exe": exe,
                "exeName": os.path.basename(exe),
                "icon": icon_url,
                "custom": custom,
            }

        # сначала пользовательские (приоритет над сканом при совпадении basename)
        for app in self._custom_apps_raw:
            e = make_entry(app, True)
            if e:
                full.append(e)
        # затем результаты сканирования
        for app in self._scanned_apps_raw:
            e = make_entry(app, False)
            if e:
                full.append(e)
        self._app_list = full
        self.appsChanged.emit()

    @Slot()
    def addCustomAppDialog(self) -> None:
        """Открывает системный файл-пикер для выбора exe-файла приложения. Добавляет его в кастом-список."""
        from PySide6.QtWidgets import QFileDialog
        path, _filt = QFileDialog.getOpenFileName(
            None, "Выбрать exe-файл приложения",
            os.environ.get("ProgramFiles", "C:\\"),
            "Программы (*.exe);;Все файлы (*)")
        if not path:
            return
        self._add_custom_app(os.path.splitext(os.path.basename(path))[0], path)

    @Slot()
    def pickAndImportConf(self) -> None:
        """Pick a VPN profile file through the standard Windows dialog."""
        from PySide6.QtWidgets import QFileDialog
        path, _filt = QFileDialog.getOpenFileName(
            None, self._tr("pick_conf_title"),
            os.path.expanduser("~"),
            "VPN profiles (*.conf *.ovpn *.json);;All files (*)")
        if not path:
            return
        self.importFromFile(path)

    @Slot(result=str)
    def pickWindowsIkev2Profile(self) -> str:
        from PySide6.QtWidgets import QInputDialog

        try:
            entries = sorted(windows_ikev2.profiles(), key=str.casefold)
        except (OSError, ValueError, subprocess.SubprocessError):
            entries = []
        if not entries:
            self.notify.emit(self._tr("ikev2_missing"), "info")
            return ""
        name, accepted = QInputDialog.getItem(None, "IKEv2", self._tr("ikev2_select"), entries, 0, False)
        return name if accepted else ""

    def _request_openvpn_credentials(self) -> tuple[str, str] | None:
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit

        dialog = QDialog(QApplication.activeWindow())
        dialog.setWindowTitle("OpenVPN")
        layout = QFormLayout(dialog)
        username, password = QLineEdit(), QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow(self._tr("openvpn_username"), username)
        layout.addRow(self._tr("openvpn_password"), password)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addRow(buttons)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(False)
        username.textChanged.connect(lambda text: ok.setEnabled(bool(text.strip())))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return username.text().strip(), password.text()
        return None

    def _add_custom_app(self, name: str, exe: str) -> None:
        if not exe or not os.path.exists(exe):
            self.notify.emit(self._tr("filenotfound", path=exe[:80]), "error")
            return
        key = os.path.basename(exe).lower()
        # дедуп: если уже есть среди custom — пропускаем
        for a in self._custom_apps_raw:
            if os.path.basename(a.get("exe", "")).lower() == key:
                self.notify.emit(self._tr("alreadyadded", name=(a.get("name") or exe)), "info")
                return
        self._custom_apps_raw.append({"name": name, "exe": exe})
        self._rebuild_app_list()
        self.notify.emit(self._tr("added", name=name), "success")

    @Slot(str)
    def removeCustomApp(self, exe_name: str) -> None:
        key = (exe_name or "").lower()
        self._custom_apps_raw = [
            a for a in self._custom_apps_raw
            if os.path.basename(a.get("exe", "")).lower() != key
        ]
        self._rebuild_app_list()

    @Slot(str)
    def setCustomAppsJson(self, json_str: str) -> None:
        """Восстановление списка пользовательских приложений из снимка настроек (на старте)."""
        try:
            arr = json.loads(json_str or "[]")
        except (ValueError, TypeError):
            arr = []
        if not isinstance(arr, list):
            return
        self._custom_apps_raw = [
            {"name": (a.get("name") or "").strip(), "exe": (a.get("exe") or "").strip()}
            for a in arr if isinstance(a, dict) and a.get("exe")
        ]
        self._rebuild_app_list()

    def _get_custom_apps_json(self) -> str:
        return json.dumps(self._custom_apps_raw, ensure_ascii=False)

    customAppsJson = Property(str, _get_custom_apps_json, notify=appsChanged)

    # ---- группы / подписки ----
    def _group_index(self, group_id: str) -> int:
        return next((i for i, group in enumerate(self._groups) if group.get("id") == group_id), -1)

    @Slot(int)
    def setCurrentGroup(self, i: int) -> None:
        if i < 0 or i >= len(self._groups) or i == self._currentGroup:
            return
        self._currentGroup = i
        self._sync_server_selection()
        self.currentGroupChanged.emit()
        self.serversChanged.emit()
        self._save_state()

    @Slot(str, str, bool)
    def addSubscription(self, name: str, url: str, auto: bool) -> None:
        gi = len(self._groups)
        self._groups = self._groups + [{
            "id": uuid4().hex, "name": name or "Новая подписка", "type": "subscription", "url": url,
            "updated": "загрузка…", "auto": auto,
            "config": {"dns": "https://1.1.1.1/dns-query", "adblock": False, "final": 0},
            "servers": [],
        }]
        self.groupsChanged.emit()
        self._save_state()
        self.setCurrentGroup(gi)
        self.notify.emit(self._tr("subloading"), "info")
        self._refresh_subscription(gi)

    _decode_subscription = staticmethod(decode_subscription)

    def _refresh_subscription(self, gi: int, *, replace_pending: bool = True) -> None:
        """Загрузить и проверить профили в фоне, привязав ответ к группе и запросу."""
        if not (0 <= gi < len(self._groups)):
            return
        group = self._groups[gi]
        url = group.get("url")
        if not url:
            return
        group_id = group["id"]
        pending = self._sub_requests.get(group_id)
        if pending:
            if not replace_pending:
                return
            pending[1].set()
        request_id = uuid4().hex
        cancelled = threading.Event()
        self._sub_requests[group_id] = (request_id, cancelled)

        def work() -> None:
            valid_servers: list = []
            invalid = 0
            try:
                text, headers = engine.fetch_subscription(url)
                if cancelled.is_set():
                    return
                if text and re.search(r"(?m)^\s*proxies\s*:", text):
                    profiles = engine.parse_clash_proxies(text)
                else:
                    profiles = (self._parse_link(link) for link in self._decode_subscription(text or ""))
                for data in profiles:
                    if cancelled.is_set():
                        return
                    if not data:
                        continue
                    server = self._make_server(data)
                    ok, _err = self._validate_server(server)
                    if ok:
                        server["_valid"] = True
                        valid_servers.append(server)
                    else:
                        invalid += 1
                profile_interval = engine.parse_profile_update_interval(headers)
                if not cancelled.is_set():
                    self._subDone.emit(group_id, request_id, valid_servers, text is not None,
                                       invalid, profile_interval)
            except Exception:
                if not cancelled.is_set():
                    self._subDone.emit(group_id, request_id, [], False, 0, 0)

        threading.Thread(target=work, daemon=True).start()

    @Slot(str, str, "QVariantList", bool, int, int)
    def _on_sub_done(self, group_id: str, request_id: str, servers: list, ok: bool,
                     invalid: int, profile_interval: int) -> None:
        pending = self._sub_requests.get(group_id)
        if not pending or pending[0] != request_id:
            return
        del self._sub_requests[group_id]
        gi = self._group_index(group_id)
        if gi < 0:
            return
        g = dict(self._groups[gi])
        if ok and servers:
            if profile_interval > 0:
                g["profileUpdateInterval"] = profile_interval
            else:
                g.pop("profileUpdateInterval", None)
            g["servers"] = self._reconcile_subscription_servers(g["servers"], servers)
            g["updated"] = "только что"
            g["lastUpdatedAt"] = time.time()
            if invalid:
                self.notify.emit(self._tr("subupdatedskip", name=g['name'], n=len(servers), skip=invalid), "info")
            else:
                self.notify.emit(self._tr("subupdated", name=g['name'], n=len(servers)), "success")
        elif ok and invalid:
            g["updated"] = "ошибка"
            self.notify.emit(self._tr("suballinvalid", n=invalid), "error")
        elif ok:
            g["updated"] = "пусто"
            self.notify.emit(self._tr("subempty"), "error")
        else:
            g["updated"] = "ошибка загрузки"
            self.notify.emit(self._tr("subloadfail", name=g["name"]), "error")
        self._groups = self._groups[:gi] + [g] + self._groups[gi + 1:]
        self.groupsChanged.emit()
        if ok and servers and gi == self._currentGroup:
            self._sync_server_selection()
            self.serversChanged.emit()
            self.pingAll()
        self._save_state()

    @Slot(int)
    def removeGroup(self, i: int) -> None:
        if i <= 0 or i >= len(self._groups):
            return
        pending = self._sub_requests.pop(self._groups[i]["id"], None)
        if pending:
            pending[1].set()
        self._groups = self._groups[:i] + self._groups[i + 1:]
        if self._currentGroup == i:
            self._currentGroup = 0
            self._sync_server_selection()
        elif self._currentGroup > i:
            self._currentGroup -= 1
        self.groupsChanged.emit()
        self.currentGroupChanged.emit()
        self.serversChanged.emit()
        self._save_state()

    @Slot(int)
    def updateGroup(self, i: int) -> None:
        if i < 0 or i >= len(self._groups):
            return
        if self._groups[i].get("url"):
            self.notify.emit(self._tr("subrefreshing"), "info")
            self._refresh_subscription(i)
        else:                              # ручная группа — просто перемерить пинги
            self.pingAll()

    @Slot(int, bool)
    def setGroupAuto(self, i: int, val: bool) -> None:
        if i < 0 or i >= len(self._groups):
            return
        g = dict(self._groups[i])
        g["auto"] = val
        self._groups = self._groups[:i] + [g] + self._groups[i + 1:]
        self.groupsChanged.emit()
        self._save_state()

    # ---- фоновое авто-обновление подписок ----
    @Slot(bool)
    def setSubAutoRefresh(self, on: bool) -> None:
        """Глобальный «мастер-выключатель»: используется только для подписок без своего
        Profile-Update-Interval header'а. Подписки с серверным интервалом обновляются всегда."""
        self._sub_auto_refresh = bool(on)

    @Slot(int)
    def setSubRefreshInterval(self, hours: int) -> None:
        """Глобальный интервал — fallback для подписок без серверного header'а. Часы."""
        self._sub_refresh_h = max(1, int(hours))

    def _effective_sub_interval_h(self, g: dict) -> int:
        """Эффективный интервал refresh для группы в часах. 0 = не обновлять.
        Приоритет: серверный Profile-Update-Interval header > глобальная настройка (+ per-sub Auto)."""
        sub_h = int(g.get("profileUpdateInterval") or 0)
        if sub_h > 0:
            return sub_h
        # без header — на усмотрение юзера
        if not self._sub_auto_refresh:
            return 0
        if g.get("auto") is False:
            return 0
        return int(self._sub_refresh_h)

    def _auto_refresh_all_subs(self) -> None:
        """Scheduler-тик (раз в 60с): для каждой группы вычисляем эффективный интервал,
        смотрим когда был последний refresh — если пора, дёргаем _refresh_subscription."""
        now = time.time()
        for i, g in enumerate(self._groups):
            if not g.get("url"):
                continue
            eff_h = self._effective_sub_interval_h(g)
            if eff_h <= 0:
                continue
            last = float(g.get("lastUpdatedAt") or 0)
            if now - last >= eff_h * 3600:
                self._refresh_subscription(i, replace_pending=False)

    # ---- сервера (профили) ----
    _PROFILE_KEYS = profiles.PROFILE_KEYS
    _make_server = staticmethod(profiles.make_server)
    _dedup_key = staticmethod(profiles.profile_key)
    _reconcile_subscription_servers = staticmethod(profiles.reconcile_subscription_servers)

    def _append_group_servers(self, incoming: list[dict]) -> int:
        servers = list(self._cur()["servers"])
        known = {self._dedup_key(s) for s in servers}
        added = 0
        for server in incoming:
            key = self._dedup_key(server)
            if key not in known:
                known.add(key)
                servers.append(server)
                added += 1
        if added:
            self._replace_group_servers(servers)
        duplicates = len(incoming) - added
        if duplicates:
            self.notify.emit(self._tr("subdedup", n=duplicates), "info")
        return added

    def _replace_group_servers(self, servers: list) -> None:
        g = dict(self._groups[self._currentGroup])
        g["servers"] = servers
        self._groups = (self._groups[:self._currentGroup] + [g]
                        + self._groups[self._currentGroup + 1:])
        self._sync_server_selection()
        self.groupsChanged.emit()
        self.serversChanged.emit()
        self._save_state()

    def _validate_server(self, srv: dict) -> tuple[bool, str]:
        """Прогоняет профиль через sing-box check (нашу же gen_config). Возвращает (ok, message).
        Ловит: невалидные ключи reality, кривой UUID, неверная encryption-строка, и т.п. — то, что
        иначе всплыло бы только при connect."""
        if not srv or (not srv.get("nativeOptions") and (not srv.get("address") or not srv.get("port"))):
            return False, "нет адреса или порта"
        try:
            if srv.get("protocol") == "ikev2":
                windows_ikev2.validate_name(srv["address"])
                return True, ""
            if srv.get("openvpnAskCredentials"):
                options = {**srv["nativeOptions"], "username": "check-only", "password": "check-only"}
                srv = {**srv, "nativeOptions": options}
            ok, msg = engine.validate_profile(srv)
        except Exception as e:
            return False, str(e)[:120]
        if ok:
            return True, ""
        # упрощаем сообщение — берём последнюю строку с FATAL/error/invalid + чистим ANSI-цвета
        ansi_re = re.compile(r"\x1b\[[0-9;]*m")
        for line in reversed((msg or "").splitlines()):
            clean = ansi_re.sub("", line).strip()
            ll = clean.lower()
            if "fatal" in ll or "error" in ll or "invalid" in ll:
                # обрезаем технический префикс "FATAL[0000] " если есть
                clean = re.sub(r"^(FATAL|ERROR|WARN)\[\d+\]\s*", "", clean)
                return False, clean[:140]
        return False, ansi_re.sub("", msg or "невалидный конфиг")[:140]

    @Slot("QVariantMap")
    def addServer(self, data: dict) -> None:
        srv = self._make_server(data)
        ok, err = self._validate_server(srv)
        srv["_valid"] = ok                  # кэш для будущих _valid_servers_of_group
        if not ok:
            self.notify.emit(self._tr("srvnotadded", err=err), "error")
            return
        if self._append_group_servers([srv]):
            self.notify.emit(self._tr("srvadded", name=srv["country"]), "success")

    @Slot(int, "QVariantMap")
    def updateServer(self, i: int, data: dict) -> None:
        servers = list(self._cur()["servers"])
        if i < 0 or i >= len(servers):
            return
        old = servers[i]
        profile = {key: old[key] for key in self._PROFILE_KEYS if key in old}
        if data.get("protocol") != old.get("protocol"):
            profile.clear()
        profile.update(data)
        srv = self._make_server(profile)
        srv["id"] = old["id"]
        srv["fav"] = old.get("fav", False)
        if self._dedup_key(srv) == self._dedup_key(old):
            for field in ("ping", "speedMbps", "speedAt"):
                if field in old:
                    srv[field] = old[field]
        ok, err = self._validate_server(srv)
        srv["_valid"] = ok
        if not ok:
            self.notify.emit(self._tr("srvnotsaved", err=err), "error")
            return
        servers[i] = srv
        self._replace_group_servers(servers)
        self.notify.emit(self._tr("srvupdated", name=srv["country"]), "info")

    @Slot(int)
    def removeServer(self, i: int) -> None:
        servers = list(self._cur()["servers"])
        if i < 0 or i >= len(servers):
            return
        name = servers[i].get("country", "")
        del servers[i]
        self._replace_group_servers(servers)
        self.notify.emit(self._tr("srvremoved", name=name), "info")

    @Slot(int)
    def duplicateServer(self, i: int) -> None:
        servers = list(self._cur()["servers"])
        if i < 0 or i >= len(servers):
            return
        s = dict(servers[i])
        s["id"] = uuid4().hex
        s["country"] = (s.get("country", "") + " (копия)")
        s["name"] = s["country"]
        servers.insert(i + 1, s)
        self._replace_group_servers(servers)
        self.notify.emit(self._tr("srvduplicated", name=s["country"]), "success")

    @Slot(int)
    def toggleFavorite(self, i: int) -> None:
        servers = list(self._cur()["servers"])
        if i < 0 or i >= len(servers):
            return
        s = dict(servers[i])
        s["fav"] = not s.get("fav", False)
        servers[i] = s
        self._replace_group_servers(servers)

    # ---- импорт / шеринг ----
    _parse_link = staticmethod(profiles.parse_link)

    def _import_text(self, text: str) -> int:
        links = [x for x in re.split(r"\s+", text or "") if x.strip()]
        parsed = [d for d in (self._parse_link(l) for l in links) if d]
        if not parsed:
            self.notify.emit(self._tr("noLinks"), "error")
            return 0
        return self._import_profiles(parsed)

    def _import_profiles(self, parsed: list[dict]) -> int:
        # health-check: пропускаем те, что не проходят sing-box check
        added, skipped = [], 0
        first_error = ""
        for data in parsed:
            srv = self._make_server(data)
            ok, error = self._validate_server(srv)
            if ok:
                added.append(srv)
            else:
                skipped += 1
                first_error = first_error or error
        if not added:
            self.notify.emit(self._tr("srvnotsaved", err=first_error), "error")
            return 0
        count = self._append_group_servers(added)
        if count:
            if skipped:
                self.notify.emit(self._tr("importedskip", n=count, skip=skipped), "info")
            else:
                self.notify.emit(self._tr("imported", n=count), "success")
        return count

    @Slot(result=int)
    def importFromClipboard(self) -> int:
        return self._import_text(QApplication.clipboard().text())

    @Slot(str, result=int)
    def importText(self, text: str) -> int:
        return self._import_text(text)

    @Slot(str, result=int)
    def importFromFile(self, path: str) -> int:
        """Drag-and-drop импорт: читает файл, сниффит формат, кидает в нужный парсер.
        Поддерживается:
          - WireGuard .conf (INI-формат с [Interface]/[Peer])
          - .txt / любой текст с vless:// vmess:// trojan:// ss:// или их base64-списком
        Возвращает количество добавленных серверов."""
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                text = f.read(native_profiles.MAX_PROFILE_FILE + 1)
        except Exception:
            self.notify.emit(self._tr("filereadfail"), "error")
            return 0
        if len(text) > native_profiles.MAX_PROFILE_FILE:
            self.notify.emit(self._tr("profiletoolarge"), "error")
            return 0
        if Path(path).suffix.lower() == ".ovpn":
            try:
                profile = openvpn_profiles.parse_ovpn(text, name=Path(path).stem)
                return self._import_profiles([profile])
            except ValueError as exc:
                self.notify.emit(self._tr("srvnotsaved", err=str(exc)), "error")
                return 0
        if Path(path).suffix.lower() == ".json" or text.lstrip().startswith("{"):
            try:
                imported = masque_profiles.parse_xray_json(text)
                return self._import_profiles(imported if imported is not None else native_profiles.import_profiles(text))
            except ValueError as exc:
                self.notify.emit(self._tr("srvnotsaved", err=str(exc)), "error")
                return 0
        # 1) WireGuard .conf — по наличию [Interface]+[Peer], даже без правильного расширения
        low = text.lower()
        if "[interface]" in low and "[peer]" in low:
            wg = engine.parse_wireguard_conf(text)
            if not wg:
                self.notify.emit(self._tr("wgbadformat"), "error")
                return 0
            # AmneziaWG-обфускация в .conf (Jc/Jmin/H1/I1/...) — поля парсятся, но runtime
            # в текущей версии Kitsune не применяется (sing-box upstream не умеет AWG).
            # Импортируем сервер как обычный WG + предупреждаем, чтобы юзер знал что
            # обфускация отключена и DPI его увидит.
            awg_keys = {"jc", "jmin", "jmax", "s0", "s1", "s2", "s3", "s4",
                        "h1", "h2", "h3", "h4", "i1", "i2", "i3", "i4", "i5"}
            if any(k in wg for k in awg_keys):
                self.notify.emit(self._tr("awg_recognized"), "info")
            srv = self._make_server(wg)
            ok, _err = self._validate_server(srv)
            srv["_valid"] = ok
            if not ok:
                self.notify.emit(self._tr("noneadded", n=1), "error")
                return 0
            count = self._append_group_servers([srv])
            if count:
                self.notify.emit(self._tr("imported", n=count), "success")
            return count
        # 2) Иначе — обычный текст со ссылками (вкл. base64-списки подписок)
        decoded = self._decode_subscription(text)
        if decoded:
            text = "\n".join(decoded)
        return self._import_text(text)

    @Slot(int, result=str)
    def serverLink(self, i: int) -> str:
        servers = self._cur()["servers"]
        if i < 0 or i >= len(servers):
            return ""
        s = servers[i]
        return profiles.server_link(s)

    @Slot(str)
    def copyToClipboard(self, text: str) -> None:
        QApplication.clipboard().setText(text or "")
        self.notify.emit(self._tr("copied"), "success")

    @Slot(int, result=str)
    def serverQr(self, i: int) -> str:
        link = self.serverLink(i)
        if not link:
            return ""
        try:
            import segno
            path = os.path.join(tempfile.gettempdir(), f"kitsune_qr_{int(time.time() * 1000)}.png")
            segno.make(link, error="m").save(path, scale=6, border=2, dark="#111111", light="#ffffff")
            return "file:///" + path.replace("\\", "/")
        except Exception:
            return ""

    # ---- internals ----
    def _set_status(self, value: str) -> None:
        if value != self._status:
            self._status = value
            self.statusChanged.emit()

    def _on_connected(self) -> None:
        if self._session_mode == "proxy" and not self._set_system_proxy(True, self._session_port):
            self._connect_failed(self._tr("proxyfail"))
            return
        self._connect_timer.stop()
        self._connected_at = time.monotonic()
        self._elapsed = 0
        self._down = self._up = 0.0
        self._exit_ip = ""
        self._traffic_hist_down.clear()
        self._traffic_hist_up.clear()
        self._traffic_hist_down.extend([0.0] * 84)
        self._traffic_hist_up.extend([0.0] * 84)
        self._set_status("connected")
        self.statsChanged.emit()
        self._tick.start()
        self.notify.emit(self._tr("connected", name=self._server), "success")
        self._refresh_exit_ip()

    def _stop_session(self) -> None:
        self._connect_timer.stop()
        self._tick.stop()
        self._connection_generation += 1
        self._sample_pending = False
        self._traffic_base = None
        self._clear_server_session()
        if self._windows_vpn:
            try:
                self._windows_vpn.close()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self._logLine.emit(f"[Windows IKEv2 disconnect] {exc}")
                self.notify.emit(self._tr("ikev2_stop_failed"), "error")
            self._windows_vpn = None
        if self._awg_tunnel_name:
            name = self._awg_tunnel_name
            ok, error = engine.awg_uninstall_tunnel(name)
            if not ok:
                self._logLine.emit(f"[awg uninstall] {error}")
                engine.awg_force_remove_tunnel(name)
                self.notify.emit(self._tr("awgstopfail"), "error")
            self._awg_tunnel_name = None
        try:
            self._core.stop()
        except (OSError, subprocess.SubprocessError) as exc:
            self._logLine.emit(f"[core stop] {exc}")
        if not self._set_system_proxy(False):
            self.notify.emit(self._tr("proxyfail"), "error")
        self._session_mode = ""
        self._elapsed = self._ping = 0
        self._down = self._up = 0.0
        self._exit_ip = ""
        self._verify_status = "idle"
        self._verify_info = {}
        self.verifyChanged.emit()
        self._set_status("disconnected")
        self.statsChanged.emit()

    def _release_firewall(self) -> None:
        if self._firewall_blocked:
            if engine.firewall_unblock_all():
                self._firewall_blocked = False
                self.statusChanged.emit()
            else:
                self.notify.emit(self._tr("ksfail"), "error")

    def _disconnect(self) -> None:
        self._retry_timer.stop()
        self._stop_session()
        self._release_firewall()

    def _connect_failed(self, message: str) -> None:
        self._stop_session()
        self.notify.emit(message, "error")
        if self._reconnect_attempts:
            self._schedule_reconnect()

    def _on_tick(self) -> None:
        if not self._windows_vpn and not self._awg_tunnel_name and not self._core.running():
            self._handle_unexpected_drop()
            return
        self._elapsed = int(time.monotonic() - self._connected_at)
        self._queue_session_sample(check_health=time.monotonic() - self._last_health_check >= 10)
        self.statsChanged.emit()

    def _queue_session_sample(self, *, check_health: bool) -> None:
        if self._sample_pending or self._status not in ("connecting", "connected"):
            return
        control = self._core.control
        name, peer = self._awg_tunnel_name, self._awg_peer
        windows_vpn = self._windows_vpn
        if windows_vpn and not check_health:
            return
        if not windows_vpn and not name and control is None:
            return
        self._sample_pending = True
        if check_health:
            self._last_health_check = time.monotonic()
        generation = self._connection_generation

        def work() -> None:
            if windows_vpn:
                try:
                    alive = windows_vpn.connected()
                except (OSError, ValueError, subprocess.SubprocessError):
                    result = (True, None, False if check_health else None, None, "")
                else:
                    result = (alive, None, alive if check_health else None, None, "")
            elif name:
                transfer = engine.awg_iface_stats(name)
                alive = transfer is not None or engine.awg_tunnel_running(name)
                traffic = (transfer[0], transfer[1]) if transfer else None
                handshake = engine.awg_peer_handshake(name, peer) if alive and check_health else 0
                healthy = (alive and 0 <= time.time() - handshake < 180) if check_health else None
                result = (alive, traffic, healthy, None, "")
            else:
                delay = None
                if check_health:
                    delay = control.delay()
                    if delay is None:
                        delay = control.delay("https://cp.cloudflare.com/generate_204", timeout_ms=3000)
                tag = control.selected() if check_health else ""
                result = (True, control.traffic(), delay is not None if check_health else None, delay, tag)
            self._sessionSample.emit(generation, result)

        threading.Thread(target=work, daemon=True).start()

    @Slot(int, object)
    def _on_session_sample(self, generation: int, result: tuple) -> None:
        if generation != self._connection_generation:
            return
        self._sample_pending = False
        alive, traffic, healthy, delay, tag = result
        if self._status == "connecting":
            # The async response may arrive after the process has terminated.
            if healthy and (self._windows_vpn or self._awg_tunnel_name or self._core.running()):
                self._traffic_base = traffic
                self._ping = delay if delay is not None else 0
                if tag:
                    self._set_auto_session_member(tag)
                self._on_connected()
            return
        if self._status != "connected":
            return
        if healthy is not None:
            self._health_failures = 0 if healthy else self._health_failures + 1
        if not alive or self._health_failures >= 3:
            self._handle_unexpected_drop()
            return
        if delay is not None:
            self._ping = delay
        if tag:
            self._set_auto_session_member(tag)
        if traffic is not None:
            if self._traffic_base is None:
                self._traffic_base = traffic
            prev_down, prev_up = self._down, self._up
            self._down = max(0, traffic[0] - self._traffic_base[0]) / 1048576.0
            self._up = max(0, traffic[1] - self._traffic_base[1]) / 1048576.0
            self._traffic_hist_down.append(max(0.0, self._down - prev_down))
            self._traffic_hist_up.append(max(0.0, self._up - prev_up))
        self.statsChanged.emit()

    def _handle_unexpected_drop(self) -> None:
        self._retry_servers = self._session_servers
        self._retry_profile_id = self._server_id
        if time.monotonic() - self._connected_at >= 30:
            self._reconnect_attempts = 0
        if self._kill_switch and engine.is_admin():
            self._firewall_blocked = engine.firewall_block_all_outbound()
            self.notify.emit(self._tr("kscut" if self._firewall_blocked else "ksfail"), "error")
        self._stop_session()
        self._schedule_reconnect()

    def _schedule_reconnect(self) -> None:
        # The current kill switch blocks all egress, including a new tunnel's handshake.
        if self._firewall_blocked or self._user_disconnected or not self._reconnect_enabled:
            return
        if self._reconnect_attempts >= self._RECONNECT_MAX:
            self.notify.emit(self._tr("dropfail"), "error")
            return
        self._reconnect_attempts += 1
        self.notify.emit(self._tr("dropped", tries=self._reconnect_attempts, max=self._RECONNECT_MAX), "info")
        self._retry_timer.start(min(1500 * 2 ** (self._reconnect_attempts - 1), 12000))

    def _reconnect_now(self) -> None:
        if self._reconnect_enabled and not self._user_disconnected:
            self._begin_connect(retrying=True)

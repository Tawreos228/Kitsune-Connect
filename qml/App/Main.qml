import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import App
import "layouts" as Layouts
import "pages" as Pages

ApplicationWindow {
    id: win
    width: 1040
    height: 690
    minimumWidth: 880
    minimumHeight: 580
    visible: true
    title: "Kitsune Connect"
    color: Theme.bg

    property int currentIndex: 0

    // закрытие окна -> уходим в трей (UI выгружается), движок продолжает работать
    onClosing: function(close) {
        if (typeof appCtl === 'undefined' || !appCtl)
            return   // прототип без трея (скрипты рендера)
        close.accepted = false
        if (win.setTray) {
            win.hide()
            appCtl.hideToTray()
        } else {
            appCtl.quit()
        }
    }

    // глифы Segoe Fluent Icons (через codepoint, чтобы не зависеть от ввода символа)
    readonly property string icoDashboard: String.fromCharCode(0xE80F)
    readonly property string icoLocations: String.fromCharCode(0xE774)
    readonly property string icoSettings: String.fromCharCode(0xE713)
    readonly property string icoAccount: String.fromCharCode(0xE77B)
    readonly property string icoChevron: String.fromCharCode(0xE70D)
    readonly property string icoDown: String.fromCharCode(0xE74B)
    readonly property string icoUp: String.fromCharCode(0xE74A)
    readonly property string icoPing: String.fromCharCode(0xE93E)  // Streaming — расходящиеся волны
    readonly property string icoTheme: String.fromCharCode(0xE706)
    readonly property string icoTray: String.fromCharCode(0xE921)
    readonly property string icoAutostart: String.fromCharCode(0xE7E8)
    readonly property string icoLink: String.fromCharCode(0xE71B)
    readonly property string icoReconnect: String.fromCharCode(0xE72C)
    readonly property string icoShield: String.fromCharCode(0xEA18)
    readonly property string icoLock: String.fromCharCode(0xE72E)
    readonly property string icoRouting: String.fromCharCode(0xE816)
    readonly property string icoDns: String.fromCharCode(0xE774)
    readonly property string icoTun: String.fromCharCode(0xE968)
    readonly property string icoMux: String.fromCharCode(0xE9D9)
    readonly property string icoSniff: String.fromCharCode(0xE9A9)
    readonly property string icoPort: String.fromCharCode(0xE7F4)
    readonly property string icoClock: String.fromCharCode(0xE916)
    readonly property string icoLogs: String.fromCharCode(0xE756)        // Repair / tools-like glyph для диагностики

    // состояния настроек (мок)
    property bool setAutostart: false
    property bool setAutoconnect: true
    property bool setReconnect: true
    property bool setKill: false
    property bool setTray: true
    // Тема: разблокировка «Китсунэ» через пасхалку (5 тапов по логотипу) — навсегда.
    // themeScheme — зеркало Theme.scheme для персиста. Восстановление: см. importSettings.
    property bool   themeUnlocked: false
    property string themeScheme:   Theme.scheme
    Connections { target: Theme; function onSchemeChanged() { win.themeScheme = Theme.scheme } }
    // первый запуск — мастер настройки (3 шага)
    property bool firstRunDone: false
    property bool wizardOpen:   false
    property int  wizardStep:   0     // 0 язык · 1 подписка · 2 готово
    property string wizardInput: ""
    // TUN / DNS / Mux / sniffing
    property bool setTun: false
    property int  tunStack: 0          // 0 gVisor · 1 system · 2 mixed
    property bool setStrictRoute: false   // ON форсит DNS в туннель (WFP) и ломает резолвинг на части сетей
    property bool setAutoFailover: false  // urltest outbound — автопереключение между серверами при падении
    property bool setSniff: true
    property bool setFakeIp: true
    property bool setMux: false
    property int  muxProto: 0          // 0 smux · 1 yamux · 2 h2mux
    property bool setLan: false
    // маршрутизация (мок)
    property int  rtProfile: 0         // 0 Авто · 1 Global · 2 RU
    property bool rtLan: true
    property bool rtRegionDirect: true
    property bool rtAdblock: false
    property bool rtProxyAll: false
    property int  rtFinal: 0           // 0 Прокси · 1 Прямо · 2 Блок
    property var  routeRules: [
        { type: "domain", value: "*.youtube.com", action: "proxy" },
        { type: "geoip",  value: "RU",            action: "direct" },
        { type: "domain", value: "*.doubleclick.net", action: "block" },
        { type: "process", value: "telegram.exe", action: "proxy" }
    ]

    // Профили маршрутизации — именованные пресеты {rt*, routeRules}. Переключаются одним кликом,
    // активный профиль авто-сохраняет правки. Дефолтный «Стандартный» не удаляется.
    property var routingProfiles: [
        { id: "default", name: T.s("misc.standard"),
          rtProfile: 0, rtLan: true, rtRegionDirect: true, rtAdblock: false, rtProxyAll: false, rtFinal: 0,
          routeRules: [
              { type: "domain", value: "*.youtube.com", action: "proxy" },
              { type: "geoip",  value: "RU",            action: "direct" },
              { type: "domain", value: "*.doubleclick.net", action: "block" },
              { type: "process", value: "telegram.exe", action: "proxy" }
          ]
        }
    ]
    property string currentProfileId: "default"
    property bool _profileLoading: false     // подавляет авто-сейв во время applyProfile

    function _findProfile(id) {
        for (var i = 0; i < routingProfiles.length; i++)
            if (routingProfiles[i].id === id) return routingProfiles[i]
        return null
    }
    function applyProfile(id) {
        var p = _findProfile(id)
        if (!p) return
        _profileLoading = true
        currentProfileId = id
        rtProfile       = p.rtProfile
        rtLan           = p.rtLan
        rtRegionDirect  = p.rtRegionDirect
        rtAdblock       = p.rtAdblock
        rtProxyAll      = p.rtProxyAll
        rtFinal         = p.rtFinal
        routeRules      = (p.routeRules || []).slice()
        _profileLoading = false
    }
    function saveActiveProfile() {
        if (_profileLoading) return
        var arr = routingProfiles.slice()
        var idx = -1
        for (var i = 0; i < arr.length; i++)
            if (arr[i].id === currentProfileId) { idx = i; break }
        if (idx < 0) return
        arr[idx] = {
            id: arr[idx].id, name: arr[idx].name,
            rtProfile: rtProfile, rtLan: rtLan, rtRegionDirect: rtRegionDirect,
            rtAdblock: rtAdblock, rtProxyAll: rtProxyAll, rtFinal: rtFinal,
            routeRules: routeRules.slice()
        }
        routingProfiles = arr
    }
    function createProfile(name) {
        var nm = (name || "").trim()
        if (!nm) return
        var newId = "p" + Date.now()
        var arr = routingProfiles.slice()
        arr.push({
            id: newId, name: nm,
            rtProfile: rtProfile, rtLan: rtLan, rtRegionDirect: rtRegionDirect,
            rtAdblock: rtAdblock, rtProxyAll: rtProxyAll, rtFinal: rtFinal,
            routeRules: routeRules.slice()
        })
        routingProfiles = arr
        applyProfile(newId)
    }
    function deleteProfile(id) {
        if (id === "default") return       // дефолтный не удаляем
        var arr = routingProfiles.filter(function(p) { return p.id !== id })
        routingProfiles = arr
        if (currentProfileId === id) applyProfile("default")
    }
    function renameProfile(id, newName) {
        var nm = (newName || "").trim()
        if (!nm) return
        var arr = routingProfiles.slice()
        for (var i = 0; i < arr.length; i++) {
            if (arr[i].id === id) {
                arr[i] = Object.assign({}, arr[i], { name: nm })
                break
            }
        }
        routingProfiles = arr
    }

    // ключ: меняется при любой правке настроек профиля — триггерит автосейв в активный
    property string _profileKey: "" + rtProfile + rtLan + rtRegionDirect + rtAdblock + rtProxyAll + rtFinal + JSON.stringify(routeRules)
    on_ProfileKeyChanged: saveActiveProfile()

    // редактируемые значения (мок)
    property string portMixed: "2080"
    property string mtu: "9000"
    property string dnsRemote: "https://1.1.1.1/dns-query"
    property string dnsDirect: "223.5.5.5"

    // авто-подстройка настроек под подписку (полностью заработает с подписками)
    property bool setAutoConf: true
    // фоновое обновление подписок (как часто Kitsune сам тянет свежие сервера)
    property bool setSubAutoRefresh: true
    property int  subRefreshInterval: 12     // часов · допустимо 3/6/12/24

    // редактор правила
    property bool ruleEditorOpen: false
    property string draftType: "domain"
    property string draftValue: ""
    property int draftAction: 0          // 0 proxy · 1 direct · 2 block
    readonly property var ruleTypes: ["domain", "geosite", "geoip", "ip", "process", "port"]
    function openRuleEditor() {
        draftType = "domain"; draftValue = ""; draftAction = 0
        ruleEditorOpen = true
    }
    function addDraftRule() {
        if (draftValue.length === 0) return
        var act = draftAction === 0 ? "proxy" : draftAction === 1 ? "direct" : "block"
        routeRules = routeRules.concat([{ type: draftType, value: draftValue, action: act }])
        ruleEditorOpen = false
    }
    function moveRule(from, to) {
        if (from === to) return
        var arr = routeRules.slice()
        var item = arr.splice(from, 1)[0]
        arr.splice(to, 0, item)
        routeRules = arr
    }

    // per-app маршрутизация на странице Routing → раздел «Приложения».
    // 3 состояния: "auto" (нет правила, юзается дефолт режима) | "proxy" (в туннель) | "direct" (мимо туннеля).
    // direct особенно полезен в TUN-режиме (исключения: банковские клиенты, Steam, корп.VPN и т.п.).
    property string appFilter: ""
    function appRouteState(exe) {
        for (var i = 0; i < routeRules.length; i++) {
            var r = routeRules[i]
            if (r.type === "process" && r.value === exe && (r.action === "proxy" || r.action === "direct"))
                return r.action
        }
        return "auto"
    }
    function setAppRouteState(exe, state) {
        // убираем существующее process-правило для exe (если есть), затем добавляем новое если state != "auto"
        var arr = routeRules.filter(function(r) {
            return !(r.type === "process" && r.value === exe)
        })
        if (state === "proxy" || state === "direct")
            arr.push({ type: "process", value: exe, action: state })
        routeRules = arr
    }
    function resetAppRules() {
        // снять все per-app правила одним кликом
        routeRules = routeRules.filter(function(r) { return r.type !== "process" })
    }
    function appsFiltered() {
        var q = (appFilter || "").trim().toLowerCase()
        var src = backend.appList || []
        if (!q) return src
        return src.filter(function(a) {
            return (a.name || "").toLowerCase().indexOf(q) >= 0
                || (a.exeName || "").toLowerCase().indexOf(q) >= 0
        })
    }

    // добавление подписки
    property bool addSubOpen: false
    property bool logsOpen: false                // панель логов ядра (скрыта по умолчанию)
    property bool importRulesOpen: false         // модалка импорта правил из чужих клиентов
    property string importDraft: ""              // черновик вставленного JSON/YAML
    property bool newProfileOpen: false          // модалка создания нового профиля маршрутизации
    property string newProfileName: ""
    property string draftSubName: ""
    property string draftSubUrl: ""
    property bool draftSubAuto: true
    function openAddSub() { draftSubName = ""; draftSubUrl = ""; draftSubAuto = true; addSubOpen = true }
    function addSub() {
        if (draftSubUrl.length === 0) return
        backend.addSubscription(draftSubName, draftSubUrl, draftSubAuto)
        addSubOpen = false
    }

    // авто-подстройка под подписку
    property string managedSub: ""    // имя подписки, управляющей настройками ("" — нет)
    function applySubscriptionConfig() {
        var g = backend.groups[backend.currentGroup]
        if (setAutoConf && g && g.type === "subscription" && g.config) {
            if (g.config.dns) dnsRemote = g.config.dns
            rtAdblock = g.config.adblock
            rtFinal = g.config.final
            managedSub = g.name
        } else {
            managedSub = ""
        }
    }
    onSetAutoConfChanged: applySubscriptionConfig()

    // снимок настроек — чтобы переживали выгрузку UI в трее (держит AppController)
    property string settingsSnapshot: "{}"
    function exportSettings() {
        settingsSnapshot = JSON.stringify({
            setAutostart: setAutostart, setReconnect: setReconnect, setKill: setKill,
            setTray: setTray, setLan: setLan, setStrictRoute: setStrictRoute, setAutoFailover: setAutoFailover,
            setSniff: setSniff, setFakeIp: setFakeIp, setMux: setMux, tunStack: tunStack,
            muxProto: muxProto, setAutoConf: setAutoConf,
            setSubAutoRefresh: setSubAutoRefresh, subRefreshInterval: subRefreshInterval,
            rtProfile: rtProfile, rtLan: rtLan, rtRegionDirect: rtRegionDirect,
            rtAdblock: rtAdblock, rtProxyAll: rtProxyAll, rtFinal: rtFinal, routeRules: routeRules,
            portMixed: portMixed, mtu: mtu, dnsRemote: dnsRemote, dnsDirect: dnsDirect,
            lang: T.lang,
            themeScheme: themeScheme, themeUnlocked: themeUnlocked,
            firstRunDone: firstRunDone,
            routingProfiles: routingProfiles, currentProfileId: currentProfileId,
            customApps: (typeof backend !== "undefined" && backend) ? JSON.parse(backend.customAppsJson || "[]") : []
        })
    }
    function importSettings() {
        var s = JSON.parse(settingsSnapshot || "{}")
        if (!s) return
        if (s.setAutostart !== undefined) setAutostart = s.setAutostart
        if (s.setReconnect !== undefined) setReconnect = s.setReconnect
        if (s.setKill !== undefined) setKill = s.setKill
        if (s.setTray !== undefined) setTray = s.setTray
        if (s.setLan !== undefined) setLan = s.setLan
        if (s.setStrictRoute !== undefined) setStrictRoute = s.setStrictRoute
        if (s.setAutoFailover !== undefined) setAutoFailover = !!s.setAutoFailover
        if (s.setSniff !== undefined) setSniff = s.setSniff
        if (s.setFakeIp !== undefined) setFakeIp = s.setFakeIp
        if (s.setMux !== undefined) setMux = s.setMux
        if (s.tunStack !== undefined) tunStack = s.tunStack
        if (s.muxProto !== undefined) muxProto = s.muxProto
        if (s.setAutoConf !== undefined) setAutoConf = s.setAutoConf
        if (s.setSubAutoRefresh !== undefined) setSubAutoRefresh = !!s.setSubAutoRefresh
        if (s.subRefreshInterval !== undefined) subRefreshInterval = parseInt(s.subRefreshInterval) || 12
        if (s.rtProfile !== undefined) rtProfile = s.rtProfile
        if (s.rtLan !== undefined) rtLan = s.rtLan
        if (s.rtRegionDirect !== undefined) rtRegionDirect = s.rtRegionDirect
        if (s.rtAdblock !== undefined) rtAdblock = s.rtAdblock
        if (s.rtProxyAll !== undefined) rtProxyAll = s.rtProxyAll
        if (s.rtFinal !== undefined) rtFinal = s.rtFinal
        if (s.routeRules !== undefined) routeRules = s.routeRules
        if (s.portMixed !== undefined) portMixed = s.portMixed
        if (s.mtu !== undefined) mtu = s.mtu
        if (s.dnsRemote !== undefined) dnsRemote = s.dnsRemote
        if (s.dnsDirect !== undefined) dnsDirect = s.dnsDirect
        if (s.lang !== undefined && (s.lang === "ru" || s.lang === "en")) T.lang = s.lang
        // тема: восстанавливаем разблокировку и активную схему
        if (s.themeUnlocked !== undefined) themeUnlocked = !!s.themeUnlocked
        if (s.themeScheme !== undefined && (s.themeScheme === "light" || s.themeScheme === "dark" || s.themeScheme === "kitsune")) {
            Theme.scheme = (s.themeScheme === "kitsune" && !themeUnlocked) ? "dark" : s.themeScheme
        }
        if (s.firstRunDone !== undefined) firstRunDone = !!s.firstRunDone
        // профили: восстанавливаем список и активный профиль (applyProfile перетрёт rt* и routeRules)
        if (s.routingProfiles !== undefined && Array.isArray(s.routingProfiles) && s.routingProfiles.length > 0)
            routingProfiles = s.routingProfiles
        if (s.currentProfileId !== undefined && _findProfile(s.currentProfileId))
            applyProfile(s.currentProfileId)
        // пользовательские приложения (вручную добавленные через файл-пикер) — отдают обратно в Backend
        if (s.customApps !== undefined && Array.isArray(s.customApps) && backend)
            backend.setCustomAppsJson(JSON.stringify(s.customApps))
        applySubscriptionConfig()
    }

    // реактивный пуш настроек маршрутизации/DNS/mux в движок (backend.applyConfig)
    function syncConfig() {
        exportSettings()
        if (typeof backend !== "undefined" && backend) backend.applyConfig(settingsSnapshot)
    }
    property string _cfgKey: "" + portMixed + setSniff + setMux + muxProto + setFakeIp
        + dnsRemote + dnsDirect + rtLan + rtRegionDirect + rtAdblock + rtProxyAll
        + rtFinal + JSON.stringify(routeRules) + tunStack + setStrictRoute + mtu + setLan + setAutoFailover
    on_CfgKeyChanged: syncConfig()
    Component.onCompleted: {
        syncConfig()
        if (backend) {
            backend.checkCoreUpdate()
            backend.checkAppUpdate()
            backend.scanApps()
            setAutostart = backend.isAutostartEnabled()   // синк UI-тумблера с реальным состоянием реестра
            // Первый запуск — открываем мастер настройки. КРИТИЧНО: проверка firstRunDone должна
            // быть ВНУТРИ Qt.callLater. Component.onCompleted срабатывает синхронно во время
            // engine.load() — РАНЬШЕ чем AppController вызовет importSettings() и установит
            // firstRunDone из persisted snapshot. Если проверять снаружи, флаг всегда false на
            // момент scheduling, и мастер открывается на каждом запуске вечно.
            Qt.callLater(function() {
                backend.setReconnectEnabled(setReconnect)
                backend.setKillSwitchEnabled(setKill)
                backend.setSubRefreshInterval(subRefreshInterval)
                backend.setSubAutoRefresh(setSubAutoRefresh)
                if (!firstRunDone) { wizardStep = 0; wizardOpen = true }
            })
            backend.setLang(T.lang)                       // i18n: язык Backend-notify
        }
    }

    // i18n: при смене языка в UI синкаем в Backend (для notify-сообщений)
    Connections {
        target: T
        function onLangChanged() { if (backend) backend.setLang(T.lang) }
    }

    // редактор профиля сервера
    property bool serverEditorOpen: false
    property string epServerId: ""
    readonly property int epIndex: serverIndex(epServerId)
    property string epName: ""
    property string epProtocol: "vless"
    property string epAddress: ""
    property string epPort: "443"
    property string epUuid: ""
    property string epEncryption: ""
    property string epPassword: ""
    property string epUsername: ""
    property string epSocksVersion: "5"
    property bool epQuic: false
    property string epMethod: "aes-256-gcm"
    property bool epTls: true
    property string epSni: ""
    property bool epReality: false
    property string epPbk: ""
    property string epSid: ""
    property string epTransport: "tcp"
    property string epPath: ""
    property string epHost: ""
    property string epServiceName: ""
    property string epWgKey: ""
    property string epFlow: ""
    // WireGuard-only:
    property string epPeerKey: ""
    property string epLocalAddr: "172.16.0.2/32"
    property string epAllowedIps: "0.0.0.0/0"
    property string epWgMtu: "1420"
    property string epPsk: ""
    readonly property var protoList: ["vless", "vmess", "trojan", "shadowsocks", "wireguard", "hysteria2", "tuic", "anytls", "naive", "socks", "http", "ikev2"]
    readonly property var ssMethods: ["aes-256-gcm", "chacha20-ietf-poly1305", "2022-blake3-aes-256-gcm"]
    readonly property var transports: ["tcp", "ws", "grpc", "httpupgrade", "xhttp"]

    function openServerEditor(index) {
        var s = backend.servers[index]
        if (index >= 0 && !s) return
        if (s && (s.nativeOptions || s.protocol === "masque" || s.externalOptions)) {
            toast.show(T.s("modal.srv.native_edit"), "info")
            return
        }
        epServerId = s ? s.id : ""
        if (index < 0) {
            epName = ""; epProtocol = "vless"; epAddress = ""; epPort = "443"
            epUuid = ""; epEncryption = ""; epPassword = ""; epMethod = "aes-256-gcm"
            epUsername = ""; epSocksVersion = "5"; epQuic = false
            epTls = true; epSni = ""; epReality = false; epPbk = ""; epSid = ""
            epTransport = "tcp"; epPath = ""; epHost = ""; epServiceName = ""
            epWgKey = ""; epFlow = ""
            epPeerKey = ""; epLocalAddr = "172.16.0.2/32"; epAllowedIps = "0.0.0.0/0"; epWgMtu = "1420"; epPsk = ""
        } else {
            epName = s.name || s.country || ""
            epProtocol = s.protocol || "vless"
            epAddress = s.address || ""
            epPort = s.port ? String(s.port) : "443"
            epUuid = s.uuid || ""
            epEncryption = s.encryption || ""
            epPassword = s.password || ""
            epUsername = s.username || ""
            epSocksVersion = s.socksVersion || "5"
            epQuic = s.quic || false
            epMethod = s.method || "aes-256-gcm"
            epTls = (s.tls !== undefined ? s.tls : true)
            epSni = s.sni || ""
            epReality = s.reality || false
            epPbk = s.pbk || ""
            epSid = s.sid || ""
            epTransport = s.transport || "tcp"
            epPath = s.path || ""
            epHost = s.host || ""
            epServiceName = s.serviceName || ""
            epWgKey = s.wgKey || ""
            epFlow = s.flow || ""
            epPeerKey = s.peerKey || ""
            epLocalAddr = s.localAddr || "172.16.0.2/32"
            epAllowedIps = s.allowedIps || "0.0.0.0/0"
            epWgMtu = (s.mtu !== undefined && s.mtu !== "") ? String(s.mtu) : "1420"
            epPsk = s.psk || ""
        }
        serverEditorOpen = true
    }
    function saveServer() {
        if (epAddress.length === 0) return
        var d = {
            name: epName, protocol: epProtocol, address: epAddress, port: epProtocol === "ikev2" ? 500 : epPort,
            uuid: epUuid, encryption: epEncryption, username: epUsername, password: epPassword, method: epMethod,
            tls: ["hysteria2", "tuic", "anytls", "naive"].indexOf(epProtocol) >= 0 || epTls,
            socksVersion: epSocksVersion, quic: epQuic,
            sni: epSni, reality: epReality, pbk: epPbk, sid: epSid,
            transport: epTransport, path: epPath, host: epHost,
            serviceName: epServiceName, wgKey: epWgKey, flow: epFlow,
            peerKey: epPeerKey, localAddr: epLocalAddr, allowedIps: epAllowedIps,
            mtu: epWgMtu, psk: epPsk
        }
        if (epServerId === "") backend.addServer(d)
        else if (epIndex < 0) return
        else backend.updateServer(epIndex, d)
        serverEditorOpen = false
    }

    // поделиться сервером (ссылка + QR)
    property bool shareOpen: false
    property string shareLink: ""
    property string shareQr: ""
    function openShare(index) {
        if (index < 0) return
        shareLink = backend.serverLink(index)
        shareQr = backend.serverQr(index)
        shareOpen = true
    }

    // подтверждение удаления
    property bool confirmOpen: false
    property string confirmText: ""
    property var confirmAction: null
    function askConfirm(text, action) { confirmText = text; confirmAction = action; confirmOpen = true }
    function doConfirm() { if (confirmAction) confirmAction(); confirmAction = null; confirmOpen = false }

    // контекстное меню сервера
    property bool ctxOpen: false
    property string ctxServerId: ""
    readonly property int ctxIndex: serverIndex(ctxServerId)
    property real ctxX: 0
    property real ctxY: 0
    function openServerCtx(serverId, x, y) { ctxServerId = serverId; ctxX = x; ctxY = y; ctxOpen = true }
    function ctxName() { var s = backend.servers[ctxIndex]; return s ? (s.country + " · " + s.city) : "" }

    readonly property var navModel: [
        { icon: icoDashboard, key: "nav.dashboard" },
        { icon: icoLocations, key: "nav.locations" },
        { icon: icoRouting,   key: "nav.routing" },
        { icon: icoSettings,  key: "nav.settings" }
    ]
    function serverIndex(serverId) {
        var s = backend.servers
        for (var i = 0; i < s.length; i++)
            if (s[i].id === serverId) return i
        return -1
    }
    function pingFor(serverId) {
        var i = serverIndex(serverId)
        return i >= 0 ? backend.servers[i].ping : 0
    }
    function fmtTraffic(mb) {
        return mb >= 1024 ? (mb / 1024).toFixed(2) + T.s("units.gb") : mb.toFixed(1) + T.s("units.mb")
    }
    function fmtTime(s) {
        var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60
        var p = function (n) { return (n < 10 ? "0" : "") + n }
        return h > 0 ? (h + ":" + p(m) + ":" + p(sec)) : (p(m) + ":" + p(sec))
    }

    // секретный жест: 5 тапов по логотипу -> разблокировка темы «Китсунэ».
    // Первая активация — разблокировка (themeUnlocked = true, навсегда) + переход на лису.
    // Последующие — обычное переключение, лиса уже постоянно живёт в ThemeToggle.
    property int logoTaps: 0
    function onLogoTap() {
        logoTaps++
        logoTapTimer.restart()
        if (logoTaps >= 5) {
            logoTaps = 0
            if (!themeUnlocked) {
                themeUnlocked = true
                Theme.scheme = "kitsune"
                toast.show(T.s("misc.bigfox"), "info")
            } else {
                Theme.scheme = (Theme.scheme === "kitsune" ? "dark" : "kitsune")
                toast.show(Theme.scheme === "kitsune" ? T.s("misc.bigfox") : T.s("misc.normalth"), "info")
            }
        }
    }

    // метка поля формы (мелкий капс)
    component FLabel: Text {
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 10
        font.weight: Font.DemiBold
        font.letterSpacing: 1
        Layout.topMargin: 2
    }

    // пункт контекстного меню
    component CtxItem: Rectangle {
        id: ci
        property string glyph: ""
        property string label: ""
        property bool danger: false
        signal clicked()
        Layout.fillWidth: true
        implicitHeight: 38
        radius: 8
        color: ciHover.hovered ? Theme.hover : "transparent"
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12; spacing: 10
            Text { text: ci.glyph; font.family: Theme.iconFamily; font.pixelSize: 14; color: ci.danger ? Theme.red : Theme.textSub; Layout.alignment: Qt.AlignVCenter }
            Text { text: ci.label; color: ci.danger ? Theme.red : Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; Layout.fillWidth: true; Layout.alignment: Qt.AlignVCenter }
        }
        HoverHandler { id: ciHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: ci.clicked() }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Layouts.Sidebar {
            Layout.fillHeight: true
            Layout.preferredWidth: implicitWidth
            compact: win.width < 940
            shell: win
        }

        Item {
            id: content
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true

            StackLayout {
                id: pages
                anchors.fill: parent
                anchors.margins: Theme.pad
                currentIndex: win.currentIndex
                onCurrentIndexChanged: pageEntrance.restart()

                NumberAnimation {
                    id: pageEntrance
                    target: pages
                    property: "opacity"
                    from: 0.6
                    to: 1
                    duration: Theme.durBase
                    easing.type: Easing.OutCubic
                }

                Pages.DashboardPage { objectName: "dashboardPage"; shell: win }
                Pages.LocationsPage { objectName: "locationsPage"; shell: win; overlayHost: content }
                Pages.RoutingPage { objectName: "routingPage"; shell: win }
                Pages.SettingsPage { objectName: "settingsPage"; shell: win }
            }

            // контекстное меню сервера (правый клик)
            MouseArea {
                anchors.fill: parent
                visible: win.ctxOpen
                z: 150
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                onClicked: win.ctxOpen = false
            }
            Rectangle {
                id: ctxMenu
                z: 151
                width: 226
                x: Math.max(8, Math.min(win.ctxX, content.width - width - 8))
                y: Math.max(8, Math.min(win.ctxY, content.height - height - 8))
                implicitHeight: ctxCol.implicitHeight + 12
                radius: Theme.radius
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                visible: opacity > 0.01
                opacity: win.ctxOpen ? 1 : 0
                scale: win.ctxOpen ? 1 : 0.96
                transformOrigin: Item.TopLeft
                Behavior on opacity { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    id: ctxCol
                    width: parent.width - 12
                    x: 6; y: 6
                    spacing: 1

                    CtxItem { glyph: String.fromCharCode(0xE7E8); label: T.s("ctx.connect"); onClicked: { if (win.ctxIndex >= 0) { backend.selectServer(win.ctxServerId); if (backend.status === "disconnected") backend.toggle() }; win.ctxOpen = false } }
                    CtxItem { glyph: String.fromCharCode(0xE70F); label: T.s("ctx.edit"); onClicked: { win.openServerEditor(win.ctxIndex); win.ctxOpen = false } }
                    CtxItem { glyph: String.fromCharCode(0xE8C8); label: T.s("ctx.duplicate"); onClicked: { backend.duplicateServer(win.ctxIndex); win.ctxOpen = false } }
                    CtxItem { glyph: String.fromCharCode(0xE72D); label: T.s("ctx.share"); onClicked: { win.openShare(win.ctxIndex); win.ctxOpen = false } }
                    CtxItem { glyph: String.fromCharCode(0xE71B); label: T.s("ctx.copylink"); onClicked: { backend.copyToClipboard(backend.serverLink(win.ctxIndex)); win.ctxOpen = false } }
                    CtxItem {
                        readonly property bool isFav: backend.servers[win.ctxIndex] ? backend.servers[win.ctxIndex].fav === true : false
                        glyph: String.fromCharCode(isFav ? 0xE735 : 0xE734)
                        label: isFav ? T.s("loc.fav.remove") : T.s("loc.fav.add")
                        onClicked: { backend.toggleFavorite(win.ctxIndex); win.ctxOpen = false }
                    }
                    Rectangle { Layout.fillWidth: true; Layout.leftMargin: 10; Layout.rightMargin: 10; Layout.topMargin: 4; Layout.bottomMargin: 4; height: 1; color: Theme.stroke }
                    CtxItem { glyph: String.fromCharCode(0xE74D); label: T.s("ctx.delete"); danger: true; onClicked: { var n = win.ctxName(); var serverId = win.ctxServerId; win.ctxOpen = false; win.askConfirm(T.s("confirm.delsrv") + n + T.s("confirm.tail"), function() { backend.removeServer(win.serverIndex(serverId)) }) } }
                    Rectangle { Layout.fillWidth: true; Layout.leftMargin: 10; Layout.rightMargin: 10; Layout.topMargin: 4; Layout.bottomMargin: 4; height: 1; color: Theme.stroke }
                    CtxItem { glyph: String.fromCharCode(0xE710); label: T.s("ctx.connect"); onClicked: { win.openServerEditor(-1); win.ctxOpen = false } }
                }
            }

            // оверлей: добавить подписку
            MouseArea {
                anchors.fill: parent
                visible: win.addSubOpen
                z: 200
                onClicked: win.addSubOpen = false
            }
            Rectangle {
                id: addSubModal
                z: 201
                width: 400
                anchors.centerIn: parent
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                implicitHeight: asCol.implicitHeight + 36
                visible: opacity > 0.01
                opacity: win.addSubOpen ? 1 : 0
                scale: win.addSubOpen ? 1 : 0.94
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    id: asCol
                    width: parent.width - 36
                    x: 18; y: 18
                    spacing: 10

                    Text { text: T.s("modal.sub.title"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold }

                    Text { text: T.s("modal.sub.name"); color: Theme.textMuted; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 1; font.family: Theme.fontFamily; Layout.topMargin: 2 }
                    ValueField { Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.draftSubName; placeholder: T.s("modal.sub.nameph"); onEdited: function(value) { win.draftSubName = value } }

                    Text { text: T.s("modal.sub.url"); color: Theme.textMuted; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 1; font.family: Theme.fontFamily; Layout.topMargin: 2 }
                    ValueField { Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.draftSubUrl; placeholder: T.s("modal.sub.urlph"); onEdited: function(value) { win.draftSubUrl = value } }

                    RowLayout {
                        Layout.fillWidth: true; Layout.topMargin: 4
                        Text { text: T.s("set.autoupdate"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                        Item { Layout.fillWidth: true }
                        Toggle { checked: win.draftSubAuto; onToggled: function(value) { win.draftSubAuto = value } }
                    }

                    RowLayout {
                        Layout.fillWidth: true; Layout.topMargin: 6
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 96; height: 36; radius: Theme.radius
                            color: cancelSubHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.cancel"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: cancelSubHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.addSubOpen = false }
                        }
                        Rectangle {
                            width: 116; height: 36; radius: Theme.radius
                            readonly property bool ready: win.draftSubUrl.length > 0
                            color: !ready ? Theme.surfaceAlt : (addSubHover2.hovered ? Theme.primaryHover : Theme.accent)
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            Text { anchors.centerIn: parent; text: T.s("btn.add"); color: parent.ready ? Theme.primaryText : Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                            HoverHandler { id: addSubHover2; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.addSub() }
                        }
                    }
                }
            }

            // оверлей: редактор профиля сервера
            MouseArea {
                anchors.fill: parent
                visible: win.serverEditorOpen
                z: 210
                onClicked: win.serverEditorOpen = false
            }
            Rectangle {
                id: serverEditor
                z: 211
                width: 460
                anchors.centerIn: parent
                height: Math.min(parent.height - 56, 560)
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                visible: opacity > 0.01
                opacity: win.serverEditorOpen ? 1 : 0
                scale: win.serverEditorOpen ? 1 : 0.94
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                readonly property bool pV: win.epProtocol === "vless"
                readonly property bool pVm: win.epProtocol === "vmess"
                readonly property bool pT: win.epProtocol === "trojan"
                readonly property bool pSs: win.epProtocol === "shadowsocks"
                readonly property bool pWg: win.epProtocol === "wireguard"
                readonly property bool windowsVpn: win.epProtocol === "ikev2"
                readonly property bool transportCap: pV || pVm || pT
                readonly property bool authProxy: ["naive", "socks", "http"].indexOf(win.epProtocol) >= 0
                readonly property bool quicVpn: ["hysteria2", "tuic"].indexOf(win.epProtocol) >= 0
                readonly property bool uuidCap: pV || pVm || win.epProtocol === "tuic"
                readonly property bool passwordCap: pT || pSs || authProxy || quicVpn || win.epProtocol === "anytls"
                readonly property bool tlsCap: transportCap || win.epProtocol === "http"
                readonly property bool sniCap: (tlsCap && win.epTls) || quicVpn || win.epProtocol === "naive" || win.epProtocol === "anytls"
                readonly property bool pathCap: transportCap && ["ws", "httpupgrade", "xhttp", "splithttp"].indexOf(win.epTransport) >= 0

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 12

                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: win.epServerId === "" ? T.s("misc.newsrv") : T.s("modal.srv.title"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold }
                        Item { Layout.fillWidth: true }
                        Text {
                            visible: win.epIndex >= 0
                            text: String.fromCharCode(0xE74D)
                            font.family: Theme.iconFamily; font.pixelSize: 16
                            color: delSrvHover.hovered ? Theme.red : Theme.textMuted
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            HoverHandler { id: delSrvHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler {
                                onTapped: {
                                    var serverId = win.epServerId
                                    win.askConfirm(T.s("confirm.delsrv") + win.epName + T.s("confirm.tail"), function() {
                                        backend.removeServer(win.serverIndex(serverId))
                                        win.serverEditorOpen = false
                                    })
                                }
                            }
                        }
                    }

                    Flickable {
                        id: seFlick
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: width
                        contentHeight: seFields.implicitHeight
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: ThinScrollBar {}

                        ColumnLayout {
                            id: seFields
                            width: seFlick.width
                            spacing: 10

                            FLabel { text: T.s("modal.srv.name") }
                            ValueField { Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epName; placeholder: T.s("modal.srv.nameph"); onEdited: function(value) { win.epName = value } }

                            FLabel { text: T.s("modal.srv.proto") }
                            ChipRow { Layout.fillWidth: true; options: win.protoList; current: win.epProtocol; onPicked: function(value) { win.epProtocol = value } }

                            FLabel { text: T.s(serverEditor.windowsVpn ? "modal.srv.windows_vpn" : "modal.srv.addrport") }
                            RowLayout {
                                Layout.fillWidth: true; spacing: 8
                                ValueField { Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epAddress; placeholder: serverEditor.windowsVpn ? "" : "example.com"; onEdited: function(value) { win.epAddress = value } }
                                ValueField { visible: !serverEditor.windowsVpn; fieldWidth: 92; numeric: true; text: win.epPort; placeholder: "443"; onEdited: function(value) { win.epPort = value } }
                                Button {
                                    visible: serverEditor.windowsVpn
                                    text: T.s("modal.srv.windows_pick")
                                    onClicked: {
                                        var profileName = backend.pickWindowsIkev2Profile()
                                        if (profileName) win.epAddress = profileName
                                    }
                                }
                            }

                            FLabel { visible: serverEditor.uuidCap; text: "UUID" }
                            ValueField { visible: serverEditor.uuidCap; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epUuid; placeholder: T.s("modal.srv.uuidph"); onEdited: function(value) { win.epUuid = value } }
                            FLabel { visible: serverEditor.pV; text: "VLESS ENCRYPTION (XRAY)" }
                            ValueField { visible: serverEditor.pV; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epEncryption; placeholder: "none"; onEdited: function(value) { win.epEncryption = value } }

                            FLabel { visible: serverEditor.authProxy; text: T.s("modal.srv.username") }
                            ValueField { visible: serverEditor.authProxy; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epUsername; onEdited: function(value) { win.epUsername = value } }
                            FLabel { visible: serverEditor.passwordCap; text: T.s("modal.srv.password") }
                            ValueField { visible: serverEditor.passwordCap; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epPassword; placeholder: T.s("modal.srv.passwordph"); onEdited: function(value) { win.epPassword = value } }

                            FLabel { visible: win.epProtocol === "socks"; text: "SOCKS" }
                            ChipRow { visible: win.epProtocol === "socks"; Layout.fillWidth: true; options: ["4", "4a", "5"]; current: win.epSocksVersion; onPicked: function(value) { win.epSocksVersion = value } }
                            FLabel { visible: win.epProtocol === "naive"; text: "NaiveProxy" }
                            ChipRow { visible: win.epProtocol === "naive"; Layout.fillWidth: true; options: ["HTTP/2", "QUIC"]; current: win.epQuic ? "QUIC" : "HTTP/2"; onPicked: function(value) { win.epQuic = value === "QUIC" } }

                            FLabel { visible: serverEditor.pSs; text: T.s("modal.srv.method") }
                            ChipRow { visible: serverEditor.pSs; Layout.fillWidth: true; options: win.ssMethods; current: win.epMethod; onPicked: function(value) { win.epMethod = value } }

                            FLabel { visible: serverEditor.pWg; text: T.s("modal.srv.wgkey") }
                            ValueField { visible: serverEditor.pWg; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epWgKey; placeholder: "base64 private key"; onEdited: function(value) { win.epWgKey = value } }

                            FLabel { visible: serverEditor.pWg; text: "PEER PUBLIC KEY" }
                            ValueField { visible: serverEditor.pWg; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epPeerKey; placeholder: "base64 peer public key"; onEdited: function(value) { win.epPeerKey = value } }

                            FLabel { visible: serverEditor.pWg; text: "LOCAL ADDRESS" }
                            ValueField { visible: serverEditor.pWg; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epLocalAddr; placeholder: "172.16.0.2/32"; onEdited: function(value) { win.epLocalAddr = value } }

                            FLabel { visible: serverEditor.pWg; text: "ALLOWED IPs" }
                            ValueField { visible: serverEditor.pWg; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epAllowedIps; placeholder: "0.0.0.0/0"; onEdited: function(value) { win.epAllowedIps = value } }

                            RowLayout {
                                visible: serverEditor.pWg; Layout.fillWidth: true; spacing: 12
                                ColumnLayout { spacing: 4
                                    FLabel { text: "MTU" }
                                    ValueField { fieldWidth: 90; numeric: true; text: win.epWgMtu; placeholder: "1420"; onEdited: function(value) { win.epWgMtu = value } }
                                }
                                ColumnLayout { Layout.fillWidth: true; spacing: 4
                                    FLabel { text: T.s("modal.srv.psk") }
                                    ValueField { Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epPsk; placeholder: T.s("modal.srv.pskph"); onEdited: function(value) { win.epPsk = value } }
                                }
                            }

                            FLabel { visible: serverEditor.tlsCap; text: T.s("sec.security") }
                            RowLayout {
                                visible: serverEditor.tlsCap; Layout.fillWidth: true
                                Text { text: "TLS"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 14; Layout.alignment: Qt.AlignVCenter }
                                Item { Layout.fillWidth: true }
                                Toggle { Layout.alignment: Qt.AlignVCenter; checked: win.epTls; onToggled: function(value) { win.epTls = value } }
                            }
                            FLabel { visible: serverEditor.sniCap; text: "SNI" }
                            ValueField { visible: serverEditor.sniCap; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epSni; placeholder: "server name"; onEdited: function(value) { win.epSni = value } }

                            RowLayout {
                                visible: serverEditor.pV; Layout.fillWidth: true
                                Text { text: "Reality"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 14; Layout.alignment: Qt.AlignVCenter }
                                Item { Layout.fillWidth: true }
                                Toggle { Layout.alignment: Qt.AlignVCenter; checked: win.epReality; onToggled: function(value) { win.epReality = value } }
                            }
                            FLabel { visible: serverEditor.pV && win.epReality; text: "PUBLIC KEY" }
                            ValueField { visible: serverEditor.pV && win.epReality; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epPbk; placeholder: "reality public key"; onEdited: function(value) { win.epPbk = value } }
                            FLabel { visible: serverEditor.pV && win.epReality; text: "SHORT ID" }
                            ValueField { visible: serverEditor.pV && win.epReality; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epSid; placeholder: "short id"; onEdited: function(value) { win.epSid = value } }
                            FLabel { visible: serverEditor.pV; text: "FLOW" }
                            ChipRow { visible: serverEditor.pV; Layout.fillWidth: true; options: ["none", "xtls-rprx-vision"]; current: win.epFlow.length ? win.epFlow : "none"; onPicked: function(value) { win.epFlow = (value === "none" ? "" : value) } }

                            FLabel { visible: serverEditor.transportCap; text: T.s("modal.srv.transport") }
                            ChipRow { visible: serverEditor.transportCap; Layout.fillWidth: true; options: win.transports; current: win.epTransport; onPicked: function(value) { win.epTransport = value } }
                            FLabel { visible: serverEditor.pathCap; text: "PATH" }
                            ValueField { visible: serverEditor.pathCap; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epPath; placeholder: "/path"; onEdited: function(value) { win.epPath = value } }
                            FLabel { visible: serverEditor.pathCap; text: "HOST" }
                            ValueField { visible: serverEditor.pathCap; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epHost; placeholder: "host header"; onEdited: function(value) { win.epHost = value } }
                            FLabel { visible: serverEditor.tlsCap && win.epTransport === "grpc"; text: "SERVICE NAME" }
                            ValueField { visible: serverEditor.tlsCap && win.epTransport === "grpc"; Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.epServiceName; placeholder: "grpc service"; onEdited: function(value) { win.epServiceName = value } }

                            Item { Layout.preferredHeight: 2 }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Rectangle {
                            visible: win.epIndex >= 0
                            width: shareBtnRow.implicitWidth + 24; height: 38; radius: Theme.radius
                            color: shareBtnHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Row {
                                id: shareBtnRow; anchors.centerIn: parent; spacing: 6
                                Text { text: String.fromCharCode(0xE72D); font.family: Theme.iconFamily; font.pixelSize: 14; color: Theme.text; anchors.verticalCenter: parent.verticalCenter }
                                Text { text: T.s("btn.share"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; anchors.verticalCenter: parent.verticalCenter }
                            }
                            HoverHandler { id: shareBtnHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.openShare(win.epIndex) }
                        }
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 96; height: 38; radius: Theme.radius
                            color: cancelSrvHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.cancel"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: cancelSrvHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.serverEditorOpen = false }
                        }
                        Item { width: 8 }
                        Rectangle {
                            width: 124; height: 38; radius: Theme.radius
                            readonly property bool ready: win.epAddress.length > 0 && (win.epServerId === "" || win.epIndex >= 0)
                            color: !ready ? Theme.surfaceAlt : (saveSrvHover.hovered ? Theme.primaryHover : Theme.accent)
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            Text { anchors.centerIn: parent; text: win.epServerId === "" ? T.s("misc.addbtn") : T.s("misc.savebtn"); color: parent.ready ? Theme.primaryText : Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                            HoverHandler { id: saveSrvHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.saveServer() }
                        }
                    }
                }
            }

            // оверлей: поделиться (ссылка + QR)
            MouseArea {
                anchors.fill: parent
                visible: win.shareOpen
                z: 220
                onClicked: win.shareOpen = false
            }
            Rectangle {
                id: shareModal
                z: 221
                width: 360
                anchors.centerIn: parent
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                implicitHeight: shCol.implicitHeight + 36
                visible: opacity > 0.01
                opacity: win.shareOpen ? 1 : 0
                scale: win.shareOpen ? 1 : 0.94
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    id: shCol
                    width: parent.width - 36
                    x: 18; y: 18
                    spacing: 14

                    Text { text: T.s("modal.share.title"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold; Layout.alignment: Qt.AlignHCenter }

                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        width: 200; height: 200; radius: Theme.radius; color: "white"
                        Image {
                            anchors.centerIn: parent
                            width: 176; height: 176
                            source: win.shareQr
                            cache: false
                            smooth: false
                            visible: win.shareQr.length > 0
                        }
                        Text { anchors.centerIn: parent; visible: win.shareQr.length === 0; text: T.s("modal.share.noqr"); color: "#999999"; font.family: Theme.fontFamily; font.pixelSize: 12 }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        radius: 9; color: Theme.surfaceAlt; border.width: 1; border.color: Theme.stroke
                        implicitHeight: 40
                        Text {
                            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                            verticalAlignment: Text.AlignVCenter
                            text: win.shareLink
                            color: Theme.textSub
                            font.family: Theme.fontFamily; font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Rectangle {
                            Layout.fillWidth: true
                            height: 38; radius: Theme.radius
                            color: copyHover.hovered ? Theme.primaryHover : Theme.accent
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            Text { anchors.centerIn: parent; text: T.s("btn.copylink"); color: Theme.primaryText; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                            HoverHandler { id: copyHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: backend.copyToClipboard(win.shareLink) }
                        }
                        Item { width: 8 }
                        Rectangle {
                            width: 96; height: 38; radius: Theme.radius
                            color: closeShHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.close"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: closeShHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.shareOpen = false }
                        }
                    }
                }
            }

            // оверлей: подтверждение удаления
            MouseArea {
                anchors.fill: parent
                visible: win.confirmOpen
                z: 230
                onClicked: win.confirmOpen = false
            }
            Rectangle {
                id: confirmModal
                z: 231
                width: 360
                anchors.centerIn: parent
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                implicitHeight: cfCol.implicitHeight + 36
                visible: opacity > 0.01
                opacity: win.confirmOpen ? 1 : 0
                scale: win.confirmOpen ? 1 : 0.94
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    id: cfCol
                    width: parent.width - 36
                    x: 18; y: 18
                    spacing: 16

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        Rectangle {
                            Layout.alignment: Qt.AlignTop
                            width: 38; height: 38; radius: Theme.radius
                            color: Qt.rgba(Theme.red.r, Theme.red.g, Theme.red.b, 0.15)
                            Text { anchors.centerIn: parent; text: String.fromCharCode(0xE74D); font.family: Theme.iconFamily; font.pixelSize: 16; color: Theme.red }
                        }
                        Text {
                            Layout.fillWidth: true; Layout.alignment: Qt.AlignVCenter
                            text: win.confirmText
                            color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 14; wrapMode: Text.WordWrap
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 100; height: 38; radius: Theme.radius
                            color: cfCancelHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.cancel"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: cfCancelHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.confirmOpen = false }
                        }
                        Item { width: 8 }
                        Rectangle {
                            width: 110; height: 38; radius: Theme.radius
                            color: Theme.redBg
                            border.width: 1
                            border.color: cfDelHover.hovered ? Theme.red : Theme.stroke
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            Text { anchors.centerIn: parent; text: T.s("btn.delete"); color: Theme.red; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                            HoverHandler { id: cfDelHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.doConfirm() }
                        }
                    }
                }
            }

            // оверлей: редактор правила
            MouseArea {
                anchors.fill: parent
                visible: win.ruleEditorOpen
                z: 200
                onClicked: win.ruleEditorOpen = false
            }
            Rectangle {
                id: ruleEditor
                z: 201
                width: 380
                anchors.centerIn: parent
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                implicitHeight: reCol.implicitHeight + 36
                visible: opacity > 0.01
                opacity: win.ruleEditorOpen ? 1 : 0
                scale: win.ruleEditorOpen ? 1 : 0.94
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    id: reCol
                    width: parent.width - 36
                    x: 18; y: 18
                    spacing: 12

                    Text { text: T.s("modal.rule.title"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold }

                    Text { text: T.s("modal.rule.type"); color: Theme.textMuted; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 1; font.family: Theme.fontFamily; Layout.topMargin: 2 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        Repeater {
                            model: win.ruleTypes
                            delegate: Rectangle {
                                required property var modelData
                                readonly property bool sel: win.draftType === modelData
                                width: tlabel.width + 22; height: 30; radius: Theme.radius
                                color: sel ? Theme.accent : Theme.surfaceAlt
                                border.width: 1; border.color: sel ? Theme.accent : Theme.stroke
                                Behavior on color { ColorAnimation { duration: Theme.durFast } }
                                Text { id: tlabel; anchors.centerIn: parent; text: modelData; color: sel ? Theme.primaryText : Theme.textSub; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.Medium }
                                TapHandler { onTapped: win.draftType = modelData }
                                HoverHandler { cursorShape: Qt.PointingHandCursor }
                            }
                        }
                    }

                    Text { text: T.s("modal.rule.value"); color: Theme.textMuted; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 1; font.family: Theme.fontFamily; Layout.topMargin: 2 }
                    ValueField {
                        Layout.fillWidth: true
                        text: win.draftValue
                        placeholder: T.s("modal.rule.ph")
                        onEdited: function(value) { win.draftValue = value }
                    }

                    Text { text: T.s("modal.rule.action"); color: Theme.textMuted; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 1; font.family: Theme.fontFamily; Layout.topMargin: 2 }
                    Segmented {
                        Layout.fillWidth: true
                        options: [T.s("seg.proxy"), T.s("seg.direct"), T.s("seg.block")]
                        currentIndex: win.draftAction
                        onSelected: function(index) { win.draftAction = index }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: 6
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 96; height: 36; radius: Theme.radius
                            color: cancelHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.cancel"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: cancelHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.ruleEditorOpen = false }
                        }
                        Rectangle {
                            width: 116; height: 36; radius: Theme.radius
                            readonly property bool ready: win.draftValue.length > 0
                            color: !ready ? Theme.surfaceAlt : (addHover2.hovered ? Theme.primaryHover : Theme.accent)
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            Text { anchors.centerIn: parent; text: T.s("btn.add"); color: parent.ready ? Theme.primaryText : Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                            HoverHandler { id: addHover2; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.addDraftRule() }
                        }
                    }
                }
            }

            // оверлей: панель логов ядра (открывается только из Settings)
            MouseArea {
                anchors.fill: parent
                visible: win.logsOpen
                z: 220
                onClicked: win.logsOpen = false
            }
            Rectangle {
                id: logsModal
                z: 221
                anchors.centerIn: parent
                width: Math.min(720, parent.width - 60)
                height: Math.min(520, parent.height - 80)
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                visible: opacity > 0.01
                opacity: win.logsOpen ? 1 : 0
                scale: win.logsOpen ? 1 : 0.96
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: T.s("logs.title"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold }
                        Item { Layout.fillWidth: true }
                        Text {
                            text: String.fromCharCode(0xE711)         // close glyph
                            font.family: Theme.iconFamily; font.pixelSize: 14
                            color: closeLogsHover.hovered ? Theme.red : Theme.textMuted
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            HoverHandler { id: closeLogsHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.logsOpen = false }
                        }
                    }

                    // строка поиска: case-insensitive substring; пустой фильтр = весь лог
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 32
                        radius: 9
                        color: Qt.darker(Theme.surface, 1.3)
                        border.width: 1; border.color: logFilterField.activeFocus ? Theme.accent : Theme.stroke
                        Behavior on border.color { ColorAnimation { duration: Theme.durFast } }
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10; anchors.rightMargin: 6
                            spacing: 8
                            Text {
                                text: String.fromCharCode(0xE721)        // search glyph
                                font.family: Theme.iconFamily; font.pixelSize: 13
                                color: Theme.textMuted
                            }
                            TextField {
                                id: logFilterField
                                Layout.fillWidth: true
                                placeholderText: T.s("logs.filter")
                                color: Theme.text
                                placeholderTextColor: Theme.textMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                background: Item {}
                                selectByMouse: true
                            }
                            Text {
                                visible: logFilterField.text.length > 0
                                text: String.fromCharCode(0xE711)        // clear-x
                                font.family: Theme.iconFamily; font.pixelSize: 11
                                color: clearFilterHover.hovered ? Theme.red : Theme.textMuted
                                HoverHandler { id: clearFilterHover; cursorShape: Qt.PointingHandCursor }
                                TapHandler { onTapped: logFilterField.text = "" }
                            }
                        }
                    }

                    // моноширинный вывод с авто-скроллом вниз и подсветкой совпадений
                    Rectangle {
                        Layout.fillWidth: true; Layout.fillHeight: true
                        radius: Theme.radius
                        color: Qt.darker(Theme.surface, 1.4)
                        border.width: 1; border.color: Theme.stroke
                        Flickable {
                            id: logsFlick
                            anchors.fill: parent
                            anchors.margins: 10
                            contentWidth: width
                            contentHeight: logsText.implicitHeight
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: ThinScrollBar {}
                            // Отдельная функция фильтрации: пустой filter → весь буфер; иначе case-insensitive substring
                            function filteredText() {
                                var f = logFilterField.text
                                if (!f || f.length === 0) return backend.logsText
                                var lc = f.toLowerCase()
                                var lines = backend.logsText.split("\n")
                                var out = []
                                for (var i = 0; i < lines.length; i++) {
                                    if (lines[i].toLowerCase().indexOf(lc) !== -1) out.push(lines[i])
                                }
                                return out.length ? out.join("\n") : ""
                            }
                            Text {
                                id: logsText
                                width: logsFlick.width
                                text: logsFlick.filteredText()
                                color: Theme.text
                                font.family: "Consolas, Courier New, monospace"
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                                textFormat: Text.PlainText
                                onTextChanged: {
                                    if (logsFlick.contentHeight > logsFlick.height)
                                        logsFlick.contentY = logsFlick.contentHeight - logsFlick.height
                                }
                                // Перерасчёт при изменении источника или фильтра
                                Connections {
                                    target: backend
                                    function onLogsChanged() { logsText.text = logsFlick.filteredText() }
                                }
                                Connections {
                                    target: logFilterField
                                    function onTextChanged() { logsText.text = logsFlick.filteredText() }
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: logFilterField.text.length > 0
                                  ? T.s("logs.found") + " " + (logsText.text.length > 0 ? logsText.text.split("\n").length : 0)
                                  : T.s("logs.footer")
                            color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 11
                        }
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 100; height: 32; radius: 9
                            color: copyLogsHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.copy"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: copyLogsHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: backend.copyLogs() }
                        }
                        Rectangle {
                            width: 100; height: 32; radius: 9
                            color: saveLogsHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.save"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: saveLogsHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: backend.exportLogs() }
                        }
                        Rectangle {
                            width: 96; height: 32; radius: 9
                            color: clearLogsHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.clear"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: clearLogsHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: backend.clearLogs() }
                        }
                    }
                }
            }

            // оверлей: импорт правил маршрутизации из чужих клиентов
            MouseArea {
                anchors.fill: parent
                visible: win.importRulesOpen
                z: 230
                onClicked: win.importRulesOpen = false
            }
            Rectangle {
                id: importRulesModal
                z: 231
                anchors.centerIn: parent
                width: Math.min(640, parent.width - 60)
                height: Math.min(480, parent.height - 80)
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                visible: opacity > 0.01
                opacity: win.importRulesOpen ? 1 : 0
                scale: win.importRulesOpen ? 1 : 0.96
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: T.s("modal.imp.title"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold }
                        Item { Layout.fillWidth: true }
                        Text {
                            text: String.fromCharCode(0xE711)
                            font.family: Theme.iconFamily; font.pixelSize: 14
                            color: closeImpHover.hovered ? Theme.red : Theme.textMuted
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
                            HoverHandler { id: closeImpHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.importRulesOpen = false }
                        }
                    }

                    Text {
                        text: T.s("modal.imp.hint")
                        color: Theme.textSub; font.family: Theme.fontFamily; font.pixelSize: 11; wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }

                    // область ввода (моноширинная)
                    Rectangle {
                        Layout.fillWidth: true; Layout.fillHeight: true
                        radius: Theme.radius; color: Qt.darker(Theme.surface, 1.4)
                        border.width: 1; border.color: Theme.stroke
                        Flickable {
                            id: impFlick
                            anchors.fill: parent
                            anchors.margins: 8
                            contentWidth: width
                            contentHeight: impEdit.implicitHeight
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: ThinScrollBar {}
                            TextEdit {
                                id: impEdit
                                width: impFlick.width
                                text: win.importDraft
                                onTextChanged: win.importDraft = text
                                color: Theme.text
                                font.family: "Consolas, Courier New, monospace"
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                                textFormat: TextEdit.PlainText
                                selectByMouse: true
                                selectByKeyboard: true
                                persistentSelection: true
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 116; height: 32; radius: 9
                            color: clipImpHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.fromclip"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: clipImpHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: { var n = backend.importRulesFromClipboard(); if (n > 0) win.importRulesOpen = false } }
                        }
                        Rectangle {
                            width: 136; height: 32; radius: 9
                            color: doImpHover.hovered ? Theme.primaryHover : Theme.accent
                            Text { anchors.centerIn: parent; text: T.s("btn.doimport"); color: Theme.primaryText; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                            HoverHandler { id: doImpHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: { var n = backend.importRulesText(win.importDraft); if (n > 0) win.importRulesOpen = false } }
                        }
                    }
                }
            }

            // оверлей: новый профиль маршрутизации
            MouseArea {
                anchors.fill: parent
                visible: win.newProfileOpen
                z: 240
                onClicked: win.newProfileOpen = false
            }
            Rectangle {
                id: newProfileModal
                z: 241
                width: 380
                anchors.centerIn: parent
                radius: Theme.radiusLg
                color: Theme.surface
                border.width: 1; border.color: Theme.stroke
                implicitHeight: npCol.implicitHeight + 36
                visible: opacity > 0.01
                opacity: win.newProfileOpen ? 1 : 0
                scale: win.newProfileOpen ? 1 : 0.94
                Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }


                ColumnLayout {
                    id: npCol
                    width: parent.width - 36
                    x: 18; y: 18
                    spacing: 10
                    Text { text: T.s("modal.profile.title"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold }
                    Text { text: T.s("modal.sub.name"); color: Theme.textMuted; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 1; font.family: Theme.fontFamily; Layout.topMargin: 2 }
                    ValueField { Layout.fillWidth: true; align: TextInput.AlignLeft; text: win.newProfileName; placeholder: T.s("modal.profile.ph"); onEdited: function(value) { win.newProfileName = value } }
                    Text {
                        text: T.s("modal.profile.hint")
                        color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 11; wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                    RowLayout {
                        Layout.fillWidth: true; Layout.topMargin: 6
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            width: 96; height: 36; radius: Theme.radius
                            color: cancelNPHover.hovered ? Theme.hover : "transparent"
                            border.width: 1; border.color: Theme.stroke
                            Text { anchors.centerIn: parent; text: T.s("btn.cancel"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            HoverHandler { id: cancelNPHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: win.newProfileOpen = false }
                        }
                        Rectangle {
                            width: 110; height: 36; radius: Theme.radius
                            color: createNPHover.hovered ? Theme.primaryHover : Theme.accent
                            Text { anchors.centerIn: parent; text: T.s("btn.create"); color: Theme.primaryText; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                            HoverHandler { id: createNPHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: { win.createProfile(win.newProfileName); win.newProfileOpen = false } }
                        }
                    }
                }
            }

            // тост — снизу, мягко выезжает вверх
            Toast {
                id: toast
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 18
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(440, parent.width - 48)
            }

            // ── мастер первого запуска (3 шага: язык → подписка → готово) ──
            Item {
                id: wizard
                anchors.fill: parent
                visible: opacity > 0.01
                opacity: win.wizardOpen ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.durBase } }
                z: 999

                function finish() {
                    win.firstRunDone = true
                    win.wizardOpen = false
                    if (typeof appCtl !== 'undefined' && appCtl) appCtl.persistSettings()
                }
                function submitInput() {
                    var v = win.wizardInput.trim()
                    if (v.length === 0) return
                    if (v.indexOf("http://") === 0 || v.indexOf("https://") === 0)
                        backend.addSubscription(T.s("wiz.subdefname"), v, true)
                    else
                        backend.importText(v)
                    win.wizardInput = ""
                }

                // затемнение фона + блок кликов мимо карточки
                Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.66) }
                MouseArea {
                    anchors.fill: parent
                    onClicked: function(m) { m.accepted = true }
                    onPressed: function(m) { m.accepted = true }
                }

                Rectangle {
                    id: wizCard
                    anchors.centerIn: parent
                    width: 520; height: 420
                    radius: 22
                    color: Theme.surface
                    border.width: 1; border.color: Theme.stroke
                    scale: win.wizardOpen ? 1 : 0.93
                    Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutBack } }

                    // прогресс-точки сверху
                    Row {
                        anchors.top: parent.top; anchors.topMargin: 22
                        anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 8
                        Repeater {
                            model: 3
                            delegate: Rectangle {
                                required property int index
                                width: index === win.wizardStep ? 22 : 7
                                height: 7; radius: 3.5
                                color: index <= win.wizardStep ? Theme.accent : Theme.stroke
                                Behavior on width { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                                Behavior on color { ColorAnimation { duration: Theme.durBase } }
                            }
                        }
                    }

                    // ── контент шагов
                    Item {
                        anchors.fill: parent
                        anchors.topMargin: 56
                        anchors.bottomMargin: 24
                        anchors.leftMargin: 32
                        anchors.rightMargin: 32

                        // STEP 0 — язык
                        ColumnLayout {
                            anchors.fill: parent; spacing: 18
                            visible: win.wizardStep === 0
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: "🦊"; font.pixelSize: 56
                            }
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: T.s("wiz.welcome")
                                color: Theme.text
                                font.family: Theme.fontFamily; font.pixelSize: 22; font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                Layout.maximumWidth: parent.width - 20
                                text: T.s("wiz.langhint")
                                color: Theme.textSub
                                wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
                                font.family: Theme.fontFamily; font.pixelSize: 13
                            }
                            RowLayout {
                                Layout.alignment: Qt.AlignHCenter
                                Layout.topMargin: 8
                                spacing: 14
                                Repeater {
                                    model: [{l:"ru",t:"Русский"},{l:"en",t:"English"}]
                                    delegate: Rectangle {
                                        required property var modelData
                                        readonly property bool sel: T.lang === modelData.l
                                        implicitWidth: 150; implicitHeight: 52; radius: Theme.radius
                                        color: sel ? Theme.accent : Theme.surfaceAlt
                                        border.width: 1; border.color: sel ? Theme.accent : Theme.stroke
                                        Behavior on color { ColorAnimation { duration: Theme.durFast } }
                                        Text {
                                            anchors.centerIn: parent
                                            text: modelData.t
                                            color: parent.sel ? Theme.primaryText : Theme.text
                                            font.family: Theme.fontFamily; font.pixelSize: 15; font.weight: Font.DemiBold
                                        }
                                        TapHandler { onTapped: T.lang = modelData.l }
                                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                                    }
                                }
                            }
                            Item { Layout.fillHeight: true }
                            RowLayout {
                                Layout.fillWidth: true
                                Item { Layout.fillWidth: true }
                                Rectangle {
                                    implicitWidth: 130; implicitHeight: 42; radius: Theme.radius
                                    color: Theme.accent
                                    Text { anchors.centerIn: parent; text: T.s("wiz.next"); color: Theme.primaryText
                                        font.family: Theme.fontFamily; font.pixelSize: 14; font.weight: Font.DemiBold }
                                    TapHandler { onTapped: win.wizardStep = 1 }
                                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                                }
                            }
                        }

                        // STEP 1 — подписка
                        ColumnLayout {
                            anchors.fill: parent; spacing: 14
                            visible: win.wizardStep === 1
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: T.s("wiz.subtitle")
                                color: Theme.text
                                font.family: Theme.fontFamily; font.pixelSize: 20; font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                Layout.maximumWidth: parent.width
                                text: T.s("wiz.subhint")
                                color: Theme.textSub
                                wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
                                font.family: Theme.fontFamily; font.pixelSize: 13
                            }
                            Rectangle {
                                Layout.fillWidth: true; Layout.topMargin: 8
                                implicitHeight: 110
                                radius: Theme.radius
                                color: Theme.surfaceAlt
                                border.width: 1; border.color: subTextInput.activeFocus ? Theme.accent : Theme.stroke
                                Behavior on border.color { ColorAnimation { duration: Theme.durFast } }
                                ScrollView {
                                    anchors.fill: parent; anchors.margins: 12
                                    TextArea {
                                        id: subTextInput
                                        placeholderText: T.s("wiz.subplaceholder")
                                        placeholderTextColor: Theme.textMuted
                                        text: win.wizardInput
                                        onTextChanged: win.wizardInput = text
                                        wrapMode: TextArea.Wrap
                                        color: Theme.text
                                        font.family: Theme.fontFamily; font.pixelSize: 13
                                        background: Item {}
                                    }
                                }
                            }
                            Item { Layout.fillHeight: true }
                            RowLayout {
                                Layout.fillWidth: true
                                Rectangle {
                                    implicitWidth: 100; implicitHeight: 42; radius: Theme.radius
                                    color: "transparent"; border.width: 1; border.color: Theme.stroke
                                    Text { anchors.centerIn: parent; text: T.s("wiz.back"); color: Theme.textSub
                                        font.family: Theme.fontFamily; font.pixelSize: 14 }
                                    TapHandler { onTapped: win.wizardStep = 0 }
                                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                                }
                                Item { Layout.fillWidth: true }
                                Rectangle {
                                    implicitWidth: 100; implicitHeight: 42; radius: Theme.radius
                                    color: "transparent"
                                    Text { anchors.centerIn: parent; text: T.s("wiz.skip"); color: Theme.textSub
                                        font.family: Theme.fontFamily; font.pixelSize: 14 }
                                    TapHandler { onTapped: win.wizardStep = 2 }
                                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                                }
                                Rectangle {
                                    implicitWidth: 140; implicitHeight: 42; radius: Theme.radius
                                    readonly property bool active: win.wizardInput.trim().length > 0
                                    color: active ? Theme.accent : Theme.surfaceAlt
                                    border.width: active ? 0 : 1; border.color: Theme.stroke
                                    Text { anchors.centerIn: parent; text: T.s("wiz.add"); color: parent.active ? Theme.primaryText : Theme.textMuted
                                        font.family: Theme.fontFamily; font.pixelSize: 14; font.weight: Font.DemiBold }
                                    TapHandler { enabled: parent.active; onTapped: { wizard.submitInput(); win.wizardStep = 2 } }
                                    HoverHandler { enabled: parent.active; cursorShape: Qt.PointingHandCursor }
                                }
                            }
                        }

                        // STEP 2 — готово
                        ColumnLayout {
                            anchors.fill: parent; spacing: 18
                            visible: win.wizardStep === 2
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: "✨"; font.pixelSize: 56
                            }
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: T.s("wiz.donetitle")
                                color: Theme.text
                                font.family: Theme.fontFamily; font.pixelSize: 22; font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                Layout.maximumWidth: parent.width
                                text: T.s("wiz.donehint")
                                color: Theme.textSub
                                wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
                                font.family: Theme.fontFamily; font.pixelSize: 13
                            }
                            Item { Layout.fillHeight: true }
                            Rectangle {
                                Layout.alignment: Qt.AlignHCenter
                                implicitWidth: 170; implicitHeight: 46; radius: Theme.radius
                                color: Theme.accent
                                Text { anchors.centerIn: parent; text: T.s("wiz.golet"); color: Theme.primaryText
                                    font.family: Theme.fontFamily; font.pixelSize: 15; font.weight: Font.DemiBold }
                                TapHandler { onTapped: wizard.finish() }
                                HoverHandler { cursorShape: Qt.PointingHandCursor }
                            }
                        }
                    }

                    // крестик закрытия в правом верхнем углу — на любом шаге
                    Rectangle {
                        anchors.top: parent.top; anchors.right: parent.right
                        anchors.margins: 12
                        width: 30; height: 30; radius: Theme.radius
                        color: closeHover.hovered ? Theme.surfaceAlt : "transparent"
                        Text { anchors.centerIn: parent; text: String.fromCharCode(0xE711); color: Theme.textSub
                            font.family: Theme.iconFamily; font.pixelSize: 14 }
                        HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: wizard.finish() }
                    }
                }
            }

            // Drag-and-drop импорт: WireGuard .conf или текст с ссылками vless://...
            // ВАЖНО: z выставлен в максимум, чтобы любые overlay'и/модалки/wizard НЕ перехватывали
            // drop-события. keys-фильтр убран: на Windows Qt 6 шлёт URLs не через "text/uri-list"
            // (нативный shell-drop), поэтому проверяем hasUrls в onEntered сами.
            DropArea {
                id: dropArea
                anchors.fill: parent
                z: 99999
                onEntered: function(drag) {
                    if (drag.hasUrls) drag.accept()
                    else drag.accepted = false
                }
                onDropped: function(drop) {
                    if (!drop.hasUrls) return
                    for (var i = 0; i < drop.urls.length; i++) {
                        var p = drop.urls[i].toString().replace(/^file:\/+/, "")
                        p = decodeURIComponent(p)
                        backend.importFromFile(p)
                    }
                    drop.accept()
                }
            }

            // overlay при перетаскивании — мягко затухает после drop. Под DropArea по z.
            Rectangle {
                id: dropOverlay
                anchors.fill: parent
                z: 99998
                opacity: dropArea.containsDrag ? 1 : 0
                visible: opacity > 0.01
                color: Qt.rgba(Theme.bg.r, Theme.bg.g, Theme.bg.b, 0.92)
                Behavior on opacity { NumberAnimation { duration: Theme.durBase } }

                Rectangle {
                    anchors.centerIn: parent
                    width: 380; height: 200
                    radius: Theme.radius
                    color: Theme.surface
                    border.width: 2; border.color: Theme.accent
                    scale: dropArea.containsDrag ? 1 : 0.92
                    Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutBack } }

                    ColumnLayout {
                        anchors.centerIn: parent
                        spacing: 14
                        Text {
                            Layout.alignment: Qt.AlignHCenter
                            text: String.fromCharCode(0xE898)
                            font.family: Theme.iconFamily; font.pixelSize: 48
                            color: Theme.accent
                        }
                        Text {
                            Layout.alignment: Qt.AlignHCenter
                            text: T.s("drop.dropfile")
                            color: Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: 17; font.weight: Font.DemiBold
                        }
                        Text {
                            Layout.alignment: Qt.AlignHCenter
                            text: T.s("drop.formats")
                            color: Theme.textSub
                            font.family: Theme.fontFamily; font.pixelSize: 12
                        }
                    }
                }
            }
        }
    }

    Timer { id: logoTapTimer; interval: 1500; onTriggered: win.logoTaps = 0 }

    Connections {
        target: backend
        function onNotify(message, kind) { toast.show(message, kind) }
        function onCurrentGroupChanged() {
            win.applySubscriptionConfig()
            if (win.managedSub.length > 0)
                toast.show(T.s("sub.applied") + win.managedSub + "»", "info")
        }
        // импортированные правила маршрутизации — добавляем в конец списка
        function onRulesImported(rules, fmt) {
            if (rules && rules.length > 0)
                win.routeRules = win.routeRules.concat(rules)
        }
    }
}

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Effects
import App
import "../shared" as Ui

Flickable {
    required property var shell
    contentWidth: width
    contentHeight: settingsCol.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ThinScrollBar {}

    ColumnLayout {
        id: settingsCol
        width: parent.width
        spacing: 10

        Ui.PageHeading { Layout.fillWidth: true; Layout.bottomMargin: 8; title: T.s("page.settings") }

        // баннер: настройки управляются подпиской
        Rectangle {
            Layout.fillWidth: true
            visible: shell.managedSub.length > 0
            radius: Theme.radius
            color: Theme.accentSoft
            border.width: 1; border.color: Theme.stroke
            implicitHeight: 52
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 12; spacing: 10
                Text { text: shell.icoLink; font.family: Theme.iconFamily; font.pixelSize: 16; color: Theme.accent; Layout.alignment: Qt.AlignVCenter }
                Text { Layout.fillWidth: true; Layout.alignment: Qt.AlignVCenter; text: T.s("loc.fromsub") + shell.managedSub + "»"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
                Rectangle {
                    Layout.alignment: Qt.AlignVCenter
                    width: ov.width + 24; height: 30; radius: Theme.radius
                    color: ovHover.hovered ? Theme.hover : "transparent"
                    border.width: 1; border.color: Theme.stroke
                    Text { id: ov; anchors.centerIn: parent; text: T.s("btn.manual"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.Medium }
                    HoverHandler { id: ovHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: shell.setAutoConf = false }
                }
            }
        }

        // === ЯЗЫК / LANGUAGE ===
        Text { text: T.s("sec.language"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        Rectangle {
            Layout.fillWidth: true
            radius: Theme.radius
            color: Theme.surface
            border.width: 1; border.color: Theme.stroke
            implicitHeight: langCol.implicitHeight
            ColumnLayout {
                id: langCol; width: parent.width; spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: String.fromCharCode(0xF2B7)   // globe-like glyph
                    label: T.s("label.lang")
                    sub: T.lang === "ru" ? T.s("misc.langnames") : T.s("misc.langnames.en")
                    // язык — это имя самого языка, не переводим
                    control: Segmented { width: 200; options: [T.s("misc.langname.ru"), T.s("misc.langname.en")]; currentIndex: T.lang === "en" ? 1 : 0; onSelected: function(index) { T.lang = (index === 1 ? "en" : "ru") } }
                }
            }
        }

        // === ИНТЕРФЕЙС ===
        Text { text: T.s("sec.interface"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        Rectangle {
            Layout.fillWidth: true
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.stroke
            implicitHeight: ifaceCol.implicitHeight
            ColumnLayout {
                id: ifaceCol
                width: parent.width
                spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoTheme; label: T.s("set.theme"); sub: T.s("set.theme.sub")
                    control: ThemeToggle { unlocked: shell.themeUnlocked }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoTray; label: T.s("set.tray"); sub: T.s("set.tray.sub")
                    control: Toggle { checked: shell.setTray; onToggled: function(value) { shell.setTray = value } }
                }
            }
        }

        // === ПРИЛОЖЕНИЕ (Kitsune) — версия + автообнова ===
        Text { text: T.s("sec.app"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: appCol.implicitHeight
            ColumnLayout {
                id: appCol; width: parent.width; spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoReconnect
                    label: "Kitsune"
                    sub: ("v" + backend.appVersion) +
                         (backend.appLatest && backend.appLatest !== backend.appVersion
                              ? "  ·  " + T.s("misc.available") + ": v" + backend.appLatest
                              : "")
                    control: Rectangle {
                        id: updAppCtl
                        visible: backend.appUpdateAvailable
                        // во время загрузки шире — чтобы прогресс читался
                        width: backend.appUpdating ? 220 : 110
                        Behavior on width { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                        height: 32; radius: 9
                        color: backend.appUpdating ? Theme.surfaceAlt
                             : (updAppHover.hovered ? Theme.accentSoft : "transparent")
                        Behavior on color { ColorAnimation { duration: Theme.durBase } }
                        border.width: 1
                        border.color: backend.appUpdating ? Theme.stroke : Theme.accent

                        // заливка прогресса
                        Rectangle {
                            anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom
                            anchors.margins: 1
                            width: (parent.width - 2) * backend.appUpdateProgress
                            radius: parent.radius - 1
                            color: Theme.accent
                            opacity: backend.appUpdating ? 0.85 : 0
                            Behavior on width { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                            Behavior on opacity { NumberAnimation { duration: Theme.durBase } }
                        }
                        Text {
                            anchors.centerIn: parent
                            text: backend.appUpdating
                                ? Math.round(backend.appUpdateProgress * 100) + "%"
                                : T.s("sub.update")
                            color: backend.appUpdating
                                ? (backend.appUpdateProgress > 0.5 ? Theme.primaryText : Theme.text)
                                : Theme.accent
                            font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold
                        }
                        HoverHandler { id: updAppHover; enabled: !backend.appUpdating; cursorShape: Qt.PointingHandCursor }
                        TapHandler { enabled: !backend.appUpdating; onTapped: backend.updateApp() }
                    }
                }
            }
        }

        // === СООБЩЕСТВО (Telegram + GitHub) ===
        Text { text: T.s("sec.community"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: communityCol.implicitHeight
            ColumnLayout {
                id: communityCol; width: parent.width; spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: String.fromCharCode(0xE8BD)        // ChatBubble — Telegram
                    label: T.s("set.tg")
                    sub: T.s("set.tg.sub")
                    control: Rectangle {
                        width: 110; height: 32; radius: 9
                        color: openTgHover.hovered ? Theme.accentSoft : "transparent"
                        border.width: 1; border.color: Theme.accent
                        Text {
                            anchors.centerIn: parent; text: T.s("btn.open")
                            color: Theme.accent
                            font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold
                        }
                        HoverHandler { id: openTgHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: backend.openUrl("https://t.me/KitsuneConnect") }
                    }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: String.fromCharCode(0xE943)        // Code — GitHub
                    label: T.s("set.github")
                    sub: T.s("set.github.sub")
                    control: Rectangle {
                        width: 110; height: 32; radius: 9
                        color: openGhHover.hovered ? Theme.hover : "transparent"
                        border.width: 1; border.color: Theme.stroke
                        Text {
                            anchors.centerIn: parent; text: T.s("btn.open")
                            color: Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: 13
                        }
                        HoverHandler { id: openGhHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: backend.openUrl("https://github.com/Tawreos228/Kitsune-Connect") }
                    }
                }
            }
        }

        // === ЯДРО (sing-box) — версии + автообнова ===
        Text { text: T.s("sec.core"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: coreCol.implicitHeight
            ColumnLayout {
                id: coreCol; width: parent.width; spacing: 0

                // sing-box (официальный, наш fallback) — авто-обновляется
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoReconnect
                    label: "sing-box.exe"
                    sub: (backend.coreVersion || T.s("sub.notinstalled")) +
                         (backend.coreLatest ? "  ·  " + T.s("misc.available") + ": " + backend.coreLatest : "")
                    control: Rectangle {
                        id: updCoreCtl
                        visible: backend.coreUpdateAvailable
                        width: backend.coreUpdating ? 220 : 110
                        Behavior on width { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                        height: 32; radius: 9
                        color: backend.coreUpdating ? Theme.surfaceAlt
                             : (updCoreHover.hovered ? Theme.accentSoft : "transparent")
                        Behavior on color { ColorAnimation { duration: Theme.durBase } }
                        border.width: 1
                        border.color: backend.coreUpdating ? Theme.stroke : Theme.accent

                        Rectangle {
                            anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom
                            anchors.margins: 1
                            width: (parent.width - 2) * backend.coreUpdateProgress
                            radius: parent.radius - 1
                            color: Theme.accent
                            opacity: backend.coreUpdating ? 0.85 : 0
                            Behavior on width { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                            Behavior on opacity { NumberAnimation { duration: Theme.durBase } }
                        }
                        Text {
                            anchors.centerIn: parent
                            text: backend.coreUpdating
                                ? Math.round(backend.coreUpdateProgress * 100) + "%"
                                : T.s("sub.update")
                            color: backend.coreUpdating
                                ? (backend.coreUpdateProgress > 0.5 ? Theme.primaryText : Theme.text)
                                : Theme.accent
                            font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold
                        }
                        HoverHandler { id: updCoreHover; enabled: !backend.coreUpdating; cursorShape: Qt.PointingHandCursor }
                        TapHandler { enabled: !backend.coreUpdating; onTapped: backend.updateCore() }
                    }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }

                // строка действий — ручная проверка обновлений
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoClock
                    label: T.s("set.checkup")
                    sub: T.s("set.checkup.sub")
                    control: Rectangle {
                        width: 110; height: 32; radius: 9
                        color: checkUpdHover.hovered ? Theme.hover : "transparent"
                        border.width: 1; border.color: Theme.stroke
                        Text { anchors.centerIn: parent; text: T.s("btn.check"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                        HoverHandler { id: checkUpdHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: backend.checkCoreUpdateForce() }
                    }
                }
            }
        }

        // === ПОДПИСКА ===
        Text { text: T.s("sec.subscription"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: subCol.implicitHeight
            ColumnLayout {
                id: subCol; width: parent.width; spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoLink; label: T.s("set.autoconf")
                    sub: T.s("set.autoconf.sub")
                    control: Toggle { checked: shell.setAutoConf; onToggled: function(value) { shell.setAutoConf = value } }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoReconnect
                    label: T.s("set.subautoref")
                    sub: T.s("set.subautoref.sub")
                    control: Toggle {
                        checked: shell.setSubAutoRefresh
                        onToggled: function(value) {
                            shell.setSubAutoRefresh = value
                            backend.setSubAutoRefresh(value)
                        }
                    }
                }
                // интервал — виден только если auto-refresh включён
                SettingRow {
                    Layout.fillWidth: true
                    visible: shell.setSubAutoRefresh
                    glyph: shell.icoClock
                    label: T.s("set.subinterval")
                    sub: T.s("set.subinterval.sub")
                    control: Segmented {
                        width: 220
                        options: [T.s("interval.3h"), T.s("interval.6h"), T.s("interval.12h"), T.s("interval.24h")]
                        currentIndex: shell.subRefreshInterval === 3 ? 0
                                    : shell.subRefreshInterval === 6 ? 1
                                    : shell.subRefreshInterval === 24 ? 3 : 2
                        onSelected: function(index) {
                            var h = [3, 6, 12, 24][index] || 12
                            shell.subRefreshInterval = h
                            backend.setSubRefreshInterval(h)
                        }
                    }
                }
            }
        }

        // === ПОДКЛЮЧЕНИЕ ===
        Text { text: T.s("sec.connection"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.stroke
            implicitHeight: connCol.implicitHeight
            ColumnLayout {
                id: connCol
                width: parent.width
                spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoAutostart; label: T.s("set.autostart"); sub: T.s("set.autostart.sub")
                    control: Toggle {
                        checked: shell.setAutostart
                        onToggled: function(value) { shell.setAutostart = value; backend.setAutostart(value) }
                    }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoLink; label: T.s("set.autoconnect"); sub: T.s("set.autoconnect.sub")
                    control: Toggle { checked: backend.autoConnect; onToggled: function(value) { backend.autoConnect = value } }
                }
                Rectangle { visible: backend.autoConnect; Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    visible: backend.autoConnect
                    Layout.fillWidth: true
                    glyph: shell.icoReconnect; label: T.s("set.connectto"); sub: T.s("set.connectto.sub")
                    control: Segmented { width: 220; options: [T.s("seg.last"), T.s("seg.fastest")]; currentIndex: backend.autoConnectMode; onSelected: function(index) { backend.autoConnectMode = index } }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoReconnect; label: T.s("set.reconnect"); sub: T.s("set.reconnect.sub")
                    control: Toggle {
                        checked: shell.setReconnect
                        onToggled: function(value) { shell.setReconnect = value; backend.setReconnectEnabled(value) }
                    }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoReconnect
                    label: T.s("set.failover")
                    sub: T.s("set.failover.sub")
                    control: Toggle { checked: shell.setAutoFailover; onToggled: function(value) { shell.setAutoFailover = value } }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                // URL для честного пинга: sing-box поднимает временный процесс, делает
                // handshake + GET до этого URL для каждого сервера. Мёртвые серверы
                // видны сразу — TCP-порт может быть открыт, но VLESS/Trojan handshake
                // не проходит → сервер помечен как «не работает».
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoReconnect
                    label: T.s("set.pingurl")
                    sub: T.s("set.pingurl.sub")
                    control: ValueField {
                        width: 260
                        text: backend.pingUrl
                        placeholder: "https://www.gstatic.com/generate_204"
                        onEdited: function(value) { backend.pingUrl = value }
                    }
                }
            }
        }

        // === ГОРЯЧАЯ КЛАВИША ===
        Text { text: T.s("sec.hotkey"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: hkCol.implicitHeight
            ColumnLayout {
                id: hkCol; width: parent.width; spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: String.fromCharCode(0xE765); label: T.s("set.hotkey"); sub: T.s("set.hotkey.sub")
                    control: Toggle { checked: backend.hotkeyEnabled; onToggled: function(value) { backend.hotkeyEnabled = value } }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: String.fromCharCode(0xE70F); label: T.s("set.combo"); sub: T.s("set.combo.sub")
                    control: HotkeyField {}
                }
            }
        }

        // === БЕЗОПАСНОСТЬ ===
        Text { text: T.s("sec.security"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.stroke
            implicitHeight: secCol.implicitHeight
            ColumnLayout {
                id: secCol
                width: parent.width
                spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoShield; label: T.s("set.killswitch")
                    sub: T.s("set.killswitch.sub")
                    control: Toggle {
                        checked: shell.setKill
                        onToggled: function(value) { shell.setKill = value; backend.setKillSwitchEnabled(value) }
                    }
                }
            }
        }

        // === ВХОДЯЩЕЕ ===
        Text { text: T.s("sec.inbound"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: inCol.implicitHeight
            ColumnLayout {
                id: inCol; width: parent.width; spacing: 0
                SettingRow { Layout.fillWidth: true; glyph: shell.icoPort; label: T.s("set.port"); sub: T.s("set.port.sub"); control: ValueField { fieldWidth: 90; numeric: true; text: shell.portMixed; onEdited: function(value) { shell.portMixed = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoLink; label: T.s("set.lan"); sub: T.s("set.lan.sub"); control: Toggle { checked: shell.setLan; onToggled: function(value) { shell.setLan = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoSniff; label: T.s("set.sniff"); sub: T.s("set.sniff.sub"); control: Toggle { checked: shell.setSniff; onToggled: function(value) { shell.setSniff = value } } }
            }
        }

        // === TUN ===
        Text { text: T.s("sec.tun"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: tunCol.implicitHeight
            ColumnLayout {
                id: tunCol; width: parent.width; spacing: 0
                SettingRow { Layout.fillWidth: true; glyph: shell.icoTun; label: T.s("set.tunmode"); sub: T.s("set.tunmode.sub"); control: Toggle { checked: backend.mode === "tun"; onToggled: function(value) { backend.setMode(value ? "tun" : "proxy") } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoTun; label: T.s("set.tunstack"); control: Segmented { width: 210; options: ["gVisor", "system", "mixed"]; currentIndex: shell.tunStack; onSelected: function(index) { shell.tunStack = index } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoPort; label: "MTU"; control: ValueField { fieldWidth: 90; numeric: true; text: shell.mtu; onEdited: function(value) { shell.mtu = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoShield; label: T.s("set.strict"); sub: T.s("set.strict.sub"); control: Toggle { checked: shell.setStrictRoute; onToggled: function(value) { shell.setStrictRoute = value } } }
            }
        }

        // === DNS ===
        Text { text: T.s("sec.dns"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: dnsCol.implicitHeight
            ColumnLayout {
                id: dnsCol; width: parent.width; spacing: 0
                SettingRow { Layout.fillWidth: true; glyph: shell.icoDns; label: T.s("set.dnsremote"); sub: T.s("set.dnsremote.sub"); control: ValueField { fieldWidth: 220; text: shell.dnsRemote; onEdited: function(value) { shell.dnsRemote = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoDns; label: T.s("set.dnsdirect"); sub: T.s("set.dnsdirect.sub"); control: ValueField { fieldWidth: 140; text: shell.dnsDirect; onEdited: function(value) { shell.dnsDirect = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoShield; label: T.s("set.fakeip"); sub: T.s("set.fakeip.sub"); control: Toggle { checked: shell.setFakeIp; onToggled: function(value) { shell.setFakeIp = value } } }
            }
        }

        // === MUX ===
        Text { text: T.s("sec.mux"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface; border.width: 1; border.color: Theme.stroke
            implicitHeight: muxCol.implicitHeight
            ColumnLayout {
                id: muxCol; width: parent.width; spacing: 0
                SettingRow { Layout.fillWidth: true; glyph: shell.icoMux; label: T.s("set.mux"); sub: T.s("set.mux.sub"); control: Toggle { checked: shell.setMux; onToggled: function(value) { shell.setMux = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoMux; label: T.s("set.muxproto"); control: Segmented { width: 210; options: ["smux", "yamux", "h2mux"]; currentIndex: shell.muxProto; onSelected: function(index) { shell.muxProto = index } } }
            }
        }

        // === ДИАГНОСТИКА (панель логов скрыта по умолчанию — открывается явно) ===
        Text { text: T.s("sec.diagnostics"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface
            border.width: 1; border.color: Theme.stroke
            implicitHeight: dgCol.implicitHeight
            ColumnLayout {
                id: dgCol; width: parent.width; spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoLogs
                    label: T.s("logs.title")
                    sub: T.s("logs.sub")
                    control: Rectangle {
                        id: openLogsBtn
                        width: 110; height: 32; radius: 9
                        color: openLogsHover.hovered ? Theme.hover : "transparent"
                        border.width: 1; border.color: Theme.stroke
                        Text { anchors.centerIn: parent; text: T.s("btn.open"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                        HoverHandler { id: openLogsHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: shell.logsOpen = true }
                    }
                }
            }
        }

        Item { Layout.preferredHeight: 8 }
    }
}

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Effects
import App
import "../shared" as Ui

Flickable {
    required property var shell
    contentWidth: width
    contentHeight: rtCol.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ThinScrollBar {}

    ColumnLayout {
        id: rtCol
        width: parent.width
        spacing: 10

        Ui.PageHeading { Layout.fillWidth: true; Layout.bottomMargin: 8; title: T.s("page.routing") }

        // ── Профили маршрутизации (именованные пресеты настроек+правил) ──
        Text { text: T.s("rt.profiles"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                model: shell.routingProfiles
                delegate: Rectangle {
                    id: profChip
                    required property var modelData
                    required property int index
                    readonly property bool active: shell.currentProfileId === profChip.modelData.id
                    readonly property bool removable: profChip.modelData.id !== "default"
                    height: 30
                    width: profRow.implicitWidth + (profChip.removable ? 36 : 20)
                    radius: Theme.radius
                    color: profChip.active ? Theme.accent
                         : (profHover.hovered ? Qt.lighter(Theme.surface, 1.2) : Theme.surface)
                    border.width: 1
                    border.color: profChip.active ? Theme.accent : Theme.stroke
                    Behavior on color { ColorAnimation { duration: Theme.durFast } }

                    Row {
                        id: profRow
                        anchors.left: parent.left; anchors.leftMargin: 12
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 8
                        Text {
                            text: profChip.modelData.name
                            color: profChip.active ? Theme.primaryText : Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    // крестик удаления (только для не-дефолтных)
                    Text {
                        visible: profChip.removable && (profHover.hovered || profChip.active)
                        text: String.fromCharCode(0xE711)
                        color: profChip.active ? Theme.primaryText : Theme.textMuted
                        font.family: Theme.iconFamily; font.pixelSize: 12
                        anchors.right: parent.right; anchors.rightMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        HoverHandler { id: profDelHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler {
                            onTapped: shell.askConfirm(T.s("confirm.delprof") + profChip.modelData.name + T.s("confirm.tail"),
                                                     function() { shell.deleteProfile(profChip.modelData.id) })
                        }
                    }
                    HoverHandler { id: profHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler {
                        enabled: !profDelHover.hovered
                        onTapped: shell.applyProfile(profChip.modelData.id)
                    }
                }
            }
            // "+" — добавить новый профиль
            Rectangle {
                height: 30; width: 30; radius: Theme.radius
                color: addProfHover.hovered ? Theme.hover : "transparent"
                border.width: 1; border.color: Theme.stroke
                Text { anchors.centerIn: parent; text: "+"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 16; font.weight: Font.Bold }
                HoverHandler { id: addProfHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: { shell.newProfileName = ""; shell.newProfileOpen = true } }
            }
        }
        Text {
            text: T.s("misc.profile.hint")
            color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 11; wrapMode: Text.Wrap
            Layout.fillWidth: true; Layout.bottomMargin: 8
        }

        Text { text: T.s("rt.profilefinal"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface
            border.width: 1; border.color: Theme.stroke
            implicitHeight: rtProfCol.implicitHeight
            ColumnLayout {
                id: rtProfCol
                width: parent.width; spacing: 0
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoRouting; label: T.s("set.routeprofile")
                    control: Segmented { width: 210; options: [T.s("seg.auto"), T.s("seg.global"), T.s("seg.ru")]; currentIndex: shell.rtProfile; onSelected: function(index) { shell.rtProfile = index } }
                }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow {
                    Layout.fillWidth: true
                    glyph: shell.icoShield; label: T.s("set.routefinal"); sub: T.s("set.routefinal.sub")
                    control: Segmented { width: 230; options: [T.s("seg.proxy"), T.s("seg.direct"), T.s("seg.block")]; currentIndex: shell.rtFinal; onSelected: function(index) { shell.rtFinal = index } }
                }
            }
        }

        Text { text: T.s("rt.presets"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; Layout.topMargin: 8 }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface
            border.width: 1; border.color: Theme.stroke
            implicitHeight: rtPreCol.implicitHeight
            ColumnLayout {
                id: rtPreCol
                width: parent.width; spacing: 0
                SettingRow { Layout.fillWidth: true; glyph: shell.icoLink; label: T.s("set.routelan"); sub: T.s("set.routelan.sub"); control: Toggle { checked: shell.rtLan; onToggled: function(value) { shell.rtLan = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoRouting; label: T.s("set.routeru"); sub: T.s("set.routeru.sub"); control: Toggle { checked: shell.rtRegionDirect; onToggled: function(value) { shell.rtRegionDirect = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoShield; label: T.s("set.adblock"); sub: T.s("set.adblock.sub"); control: Toggle { checked: shell.rtAdblock; onToggled: function(value) { shell.rtAdblock = value } } }
                Rectangle { Layout.fillWidth: true; Layout.leftMargin: 50; height: 1; color: Theme.stroke }
                SettingRow { Layout.fillWidth: true; glyph: shell.icoLock; label: T.s("set.proxyall"); sub: T.s("set.proxyall.sub"); control: Toggle { checked: shell.rtProxyAll; onToggled: function(value) { shell.rtProxyAll = value } } }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 8
            Text { text: T.s("rt.rules"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
            Item { Layout.fillWidth: true }
            // импорт правил из чужих клиентов
            Rectangle {
                width: importRow.implicitWidth + 22; height: 28; radius: Theme.radius
                color: importRulesHover.hovered ? Theme.hover : "transparent"
                border.width: 1; border.color: Theme.stroke
                Row {
                    id: importRow; anchors.centerIn: parent; spacing: 6
                    Text { text: String.fromCharCode(0xE8B5); font.family: Theme.iconFamily; font.pixelSize: 13; color: Theme.textSub; anchors.verticalCenter: parent.verticalCenter }
                    Text { text: T.s("btn.importrules"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.Medium; anchors.verticalCenter: parent.verticalCenter }
                }
                HoverHandler { id: importRulesHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: { shell.importDraft = ""; shell.importRulesOpen = true } }
            }
            Rectangle {
                width: addRow.implicitWidth + 24; height: 28; radius: Theme.radius
                color: addHover.hovered ? Theme.primaryHover : Theme.primary
                Behavior on color { ColorAnimation { duration: Theme.durFast } }
                Row {
                    id: addRow
                    anchors.centerIn: parent
                    spacing: 6
                    Text { text: "+"; color: Theme.primaryText; font.family: Theme.fontFamily; font.pixelSize: 16; font.weight: Font.Bold; anchors.verticalCenter: parent.verticalCenter }
                    Text { text: T.s("btn.rule"); color: Theme.primaryText; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                }
                HoverHandler { id: addHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: shell.openRuleEditor() }
            }
        }
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface
            border.width: 1; border.color: Theme.stroke
            implicitHeight: Math.max(52, rulesList.contentHeight)
            clip: true
            ListView {
                id: rulesList
                anchors.fill: parent
                interactive: false
                model: shell.routeRules
                delegate: Item {
                    id: rwrap
                    required property int index
                    required property var modelData
                    width: rulesList.width
                    // process-правила управляются секцией «ПРИЛОЖЕНИЯ» ниже — не показываем дубликат
                    // в общем списке. height:0 + visible:false: ListView их пропускает по высоте,
                    // но индексы остаются исходными → drag-sort/remove работают без мапинга.
                    readonly property bool _hidden: rwrap.modelData.type === "process"
                    visible: !rwrap._hidden
                    height: rwrap._hidden ? 0 : 52
                    z: dragMa.drag.active ? 2 : 1
                    readonly property color actColor: modelData.action === "proxy" ? Theme.accent
                        : modelData.action === "direct" ? Theme.green : Theme.red
                    readonly property string actText: modelData.action === "proxy" ? T.s("seg.proxy")
                        : modelData.action === "direct" ? T.s("seg.direct") : T.s("seg.block")

                    Rectangle {
                        id: rcontent
                        width: rwrap.width
                        height: 52
                        y: 0
                        color: dragMa.drag.active ? Theme.surfaceAlt : "transparent"
                        Behavior on y { enabled: !dragMa.drag.active; NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                        Behavior on color { ColorAnimation { duration: Theme.durFast } }

                        Rectangle { visible: rwrap.index > 0 && !dragMa.drag.active; anchors.top: parent.top; x: 16; width: parent.width - 32; height: 1; color: Theme.stroke }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12; anchors.rightMargin: 16
                            spacing: 10
                            Item {
                                Layout.alignment: Qt.AlignVCenter
                                implicitWidth: 26; implicitHeight: 44
                                Rectangle {
                                    anchors.centerIn: parent
                                    width: 24; height: 30; radius: 7
                                    color: dragMa.pressed ? Theme.surfaceAlt : dragMa.containsMouse ? Theme.hover : "transparent"
                                    Behavior on color { ColorAnimation { duration: Theme.durFast } }
                                }
                                Text {
                                    anchors.centerIn: parent
                                    text: String.fromCharCode(0xE700)
                                    font.family: Theme.iconFamily; font.pixelSize: 15
                                    color: dragMa.pressed ? Theme.accent : dragMa.containsMouse ? Theme.text : Theme.textMuted
                                    Behavior on color { ColorAnimation { duration: Theme.durFast } }
                                }
                                MouseArea {
                                    id: dragMa
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.SizeVerCursor
                                    preventStealing: true
                                    drag.target: rcontent
                                    drag.axis: Drag.YAxis
                                    onReleased: {
                                        var shift = Math.round(rcontent.y / rwrap.height)
                                        var t = Math.max(0, Math.min(shell.routeRules.length - 1, rwrap.index + shift))
                                        rcontent.y = 0
                                        shell.moveRule(rwrap.index, t)
                                    }
                                }
                            }
                            Rectangle {
                                Layout.alignment: Qt.AlignVCenter
                                width: tt.width + 16; height: 22; radius: 6
                                color: Theme.surfaceAlt
                                Text { id: tt; anchors.centerIn: parent; text: rwrap.modelData.type; color: Theme.textSub; font.family: Theme.fontFamily; font.pixelSize: 10; font.weight: Font.DemiBold }
                            }
                            Text {
                                Layout.fillWidth: true; Layout.alignment: Qt.AlignVCenter
                                text: rwrap.modelData.value
                                color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; elide: Text.ElideRight
                            }
                            Rectangle {
                                Layout.alignment: Qt.AlignVCenter
                                width: at.width + 18; height: 24; radius: Theme.radius
                                color: Qt.rgba(rwrap.actColor.r, rwrap.actColor.g, rwrap.actColor.b, 0.16)
                                Text { id: at; anchors.centerIn: parent; text: rwrap.actText; color: rwrap.actColor; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
                            }
                            Text {
                                Layout.alignment: Qt.AlignVCenter
                                text: String.fromCharCode(0xE711); color: rdelHover.hovered ? Theme.red : Theme.textMuted
                                font.family: Theme.iconFamily; font.pixelSize: 13
                                Behavior on color { ColorAnimation { duration: Theme.durFast } }
                                HoverHandler { id: rdelHover; cursorShape: Qt.PointingHandCursor }
                                TapHandler { onTapped: shell.routeRules = shell.routeRules.filter(function(r, i) { return i !== rwrap.index }) }
                            }
                        }
                    }
                }
            }
        }

        // === ПРИЛОЖЕНИЯ — per-app проксирование (тумблеры) ===
        RowLayout {
            Layout.fillWidth: true; Layout.topMargin: 14
            Text { text: T.s("rt.apps"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
            Item { Layout.fillWidth: true }
            // мини-кнопка «Сбросить per-app правила» — видна только если есть что сбрасывать
            Rectangle {
                visible: shell.routeRules.filter(function(r) { return r.type === "process" }).length > 0
                width: 110; height: 28; radius: 8
                color: resetAppsHover.hovered ? Theme.hover : "transparent"
                border.width: 1; border.color: Theme.stroke
                Text { anchors.centerIn: parent; text: T.s("btn.reset"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12 }
                HoverHandler { id: resetAppsHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: shell.askConfirm(T.s("confirm.delperapp"), function() { shell.resetAppRules() }) }
            }
            Rectangle {
                // кнопка «+ Добавить» — открывает системный файл-пикер для exe
                width: 105; height: 28; radius: 8
                color: addAppHover.hovered ? Theme.hover : "transparent"
                border.width: 1; border.color: Theme.stroke
                Row { anchors.centerIn: parent; spacing: 5
                    Text { text: "+"; color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: 14; font.weight: Font.Bold; anchors.verticalCenter: parent.verticalCenter }
                    Text { text: T.s("btn.add"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
                }
                HoverHandler { id: addAppHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: backend.addCustomAppDialog() }
            }
            Rectangle {
                // мини-кнопка «Пересканировать»
                width: 130; height: 28; radius: 8
                color: rescanHover.hovered ? Theme.hover : "transparent"
                border.width: 1; border.color: Theme.stroke
                Text { anchors.centerIn: parent; text: T.s("btn.rescan"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12 }
                HoverHandler { id: rescanHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: backend.scanApps() }
            }
        }
        Text {
            text: {
                var finalT = shell.rtFinal === 1 ? T.s("seg.direct") : shell.rtFinal === 2 ? T.s("seg.block") : T.s("seg.proxy")
                var p = shell._findProfile(shell.currentProfileId)
                return T.s("apps.activeprofile") + (p ? p.name : "—") + T.s("apps.defaultis") + finalT + "). "
                    + T.s("apps.action.hint")
            }
            color: Theme.textSub; font.family: Theme.fontFamily; font.pixelSize: 11; wrapMode: Text.Wrap
            Layout.fillWidth: true
        }

        // поле поиска
        ValueField {
            Layout.fillWidth: true
            align: TextInput.AlignLeft
            text: shell.appFilter
            placeholder: T.s("apps.search")
            onEdited: function(value) { shell.appFilter = value }
        }

        // список приложений
        Rectangle {
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.surface
            border.width: 1; border.color: Theme.stroke
            implicitHeight: appsCol.implicitHeight > 0 ? appsCol.implicitHeight + 8 : 56
            ColumnLayout {
                id: appsCol
                width: parent.width; spacing: 0

                // пустое состояние (на момент сканирования)
                Text {
                    visible: (backend.appList || []).length === 0
                    Layout.fillWidth: true
                    Layout.margins: 14
                    text: T.s("apps.scanning")
                    color: Theme.textSub; font.family: Theme.fontFamily; font.pixelSize: 13
                }
                Text {
                    visible: (backend.appList || []).length > 0 && shell.appsFiltered().length === 0
                    Layout.fillWidth: true
                    Layout.margins: 14
                    text: T.s("apps.notfound") + shell.appFilter + "»"
                    color: Theme.textSub; font.family: Theme.fontFamily; font.pixelSize: 13
                }

                Repeater {
                    model: shell.appsFiltered()
                    delegate: Item {
                        id: appRow
                        required property var modelData
                        required property int index
                        width: appsCol.width
                        height: 44

                        Rectangle {
                            anchors.fill: parent
                            color: appHover.hovered ? Theme.hover : "transparent"
                            HoverHandler { id: appHover }
                        }
                        Rectangle {
                            visible: appRow.index < shell.appsFiltered().length - 1
                            anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right
                            anchors.leftMargin: 50
                            height: 1; color: Theme.stroke
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 14; anchors.rightMargin: 14
                            spacing: 12
                            Image {
                                width: 22; height: 22
                                sourceSize.width: 44; sourceSize.height: 44
                                source: appRow.modelData.icon
                                fillMode: Image.PreserveAspectFit
                                smooth: true
                                Layout.alignment: Qt.AlignVCenter
                                // фоллбэк если иконки нет
                                Rectangle { anchors.fill: parent; visible: parent.status !== Image.Ready; color: Theme.surfaceAlt; radius: 4 }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 1
                                Text {
                                    text: appRow.modelData.name
                                    color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13
                                    elide: Text.ElideRight; Layout.fillWidth: true
                                }
                                Text {
                                    text: appRow.modelData.exeName
                                    color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 10
                                    elide: Text.ElideRight; Layout.fillWidth: true
                                }
                            }
                            Segmented {
                                width: 188
                                options: [T.s("seg.auto"), T.s("seg.vpn"), T.s("seg.direct")]
                                Layout.alignment: Qt.AlignVCenter
                                currentIndex: {
                                    var route = shell.appRouteState(appRow.modelData.exeName)
                                    return route === "proxy" ? 1 : route === "direct" ? 2 : 0
                                }
                                onSelected: shell.setAppRouteState(
                                    appRow.modelData.exeName,
                                    index === 1 ? "proxy" : index === 2 ? "direct" : "auto")
                            }
                            // крестик удаления — только для пользовательских (вручную добавленных)
                            Text {
                                visible: !!appRow.modelData.custom
                                text: String.fromCharCode(0xE711)
                                color: rmCustomHover.hovered ? Theme.red : Theme.textMuted
                                font.family: Theme.iconFamily; font.pixelSize: 13
                                Layout.alignment: Qt.AlignVCenter
                                Behavior on color { ColorAnimation { duration: Theme.durFast } }
                                HoverHandler { id: rmCustomHover; cursorShape: Qt.PointingHandCursor }
                                TapHandler {
                                    onTapped: {
                                        // снимаем правило, чтобы не оставить «висящее» process-правило
                                        shell.setAppRouteState(appRow.modelData.exeName, "auto")
                                        backend.removeCustomApp(appRow.modelData.exeName)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Item { Layout.preferredHeight: 8 }
    }
}

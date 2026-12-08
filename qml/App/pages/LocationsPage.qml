import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import App
import "../shared" as Ui

ColumnLayout {
    id: page

    required property var shell
    required property Item overlayHost
    property bool favoritesOnly: false
    property bool sortByPing: false
    readonly property var group: backend.groups[backend.currentGroup] || ({})
    readonly property string query: searchField.text.trim().toLowerCase()
    readonly property var servers: {
        const rows = backend.servers.filter(server => {
            if (favoritesOnly && !server.fav) return false
            const label = [server.country, server.city, server.code].join(" ").toLowerCase()
            return !query || label.includes(query)
        })
        return rows.sort((a, b) => {
            if (a.fav !== b.fav) return a.fav ? -1 : 1
            const first = a.ping > 0 ? a.ping : Infinity
            const second = b.ping > 0 ? b.ping : Infinity
            if (sortByPing && first !== second) return first < second ? -1 : 1
            return 0
        })
    }

    spacing: 12

    component ActionButton: Ui.ActionButton { implicitHeight: 36 }

    GridLayout {
        Layout.fillWidth: true
        columns: width >= 640 ? 2 : 1
        columnSpacing: 12
        rowSpacing: 8

        Ui.PageHeading {
            Layout.fillWidth: true
            title: T.s("page.locations")
        }

        RowLayout {
            spacing: 6
            ActionButton {
                text: T.s("btn.paste")
                glyph: String.fromCharCode(0xE77F)
                onClicked: backend.importFromClipboard()
            }
            ActionButton {
                text: T.s("btn.import_conf")
                glyph: String.fromCharCode(0xE8E5)
                onClicked: backend.pickAndImportConf()
            }
            ActionButton {
                text: T.s("btn.server")
                glyph: String.fromCharCode(0xE710)
                onClicked: page.shell.openServerEditor(-1)
            }
            ActionButton {
                text: T.s("btn.subscription")
                glyph: String.fromCharCode(0xE710)
                primary: true
                onClicked: page.shell.openAddSub()
            }
        }
    }

    Flow {
        Layout.fillWidth: true
        spacing: 6
        Repeater {
            model: backend.groups
            delegate: ActionButton {
                required property int index
                required property var modelData
                readonly property string label: modelData.name.length > 24
                                                ? modelData.name.slice(0, 23) + "…" : modelData.name
                text: label + "  " + modelData.servers.length
                marked: backend.currentGroup === index
                supportsToggle: true
                Accessible.name: modelData.name + " (" + modelData.servers.length + ")"
                ToolTip.visible: hovered && label !== modelData.name
                ToolTip.text: modelData.name
                onClicked: backend.setCurrentGroup(index)
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        visible: page.group.type === "subscription"
        implicitHeight: 62
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.stroke

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 10
            spacing: 8
            Text {
                text: page.shell.icoLink
                color: Theme.textSub
                font.family: Theme.iconFamily
                font.pixelSize: 16
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    text: page.group.url || ""
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    elide: Text.ElideMiddle
                }
                Text {
                    Layout.fillWidth: true
                    text: T.s("loc.updated") + (page.group.updated || "—")
                    color: Theme.textSub
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
            }
            Label {
                visible: (page.group.profileUpdateInterval || 0) > 0
                text: T.s("loc.subauto") + " " + (page.group.profileUpdateInterval || 0) + T.s("misc.shorth")
                color: Theme.textSub
                font.family: Theme.fontFamily
                font.pixelSize: 12
                ToolTip.visible: intervalHover.hovered
                ToolTip.text: T.s("loc.subauto.tt")
                HoverHandler { id: intervalHover }
            }
            Label {
                visible: !(page.group.profileUpdateInterval > 0)
                text: T.s("btn.auto")
                color: Theme.textSub
                font.family: Theme.fontFamily
                font.pixelSize: 12
            }
            Toggle {
                visible: !(page.group.profileUpdateInterval > 0)
                implicitWidth: 40
                implicitHeight: 24
                checked: page.group.auto === true
                onToggled: value => backend.setGroupAuto(backend.currentGroup, value)
            }
            ActionButton {
                text: T.s("sub.update")
                glyph: page.shell.icoReconnect
                iconOnly: true
                onClicked: backend.updateGroup(backend.currentGroup)
            }
            ActionButton {
                text: T.s("btn.delete")
                glyph: String.fromCharCode(0xE74D)
                iconOnly: true
                onClicked: {
                    const groupId = page.group.id
                    const name = page.group.name || ""
                    page.shell.askConfirm(T.s("confirm.delsub") + name + T.s("confirm.tail"), function() {
                        const index = backend.groups.findIndex(group => group.id === groupId)
                        if (index >= 0) backend.removeGroup(index)
                    })
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 6

        TextField {
            id: searchField
            Layout.fillWidth: true
            Layout.preferredHeight: 36
            Layout.minimumWidth: 100
            leftPadding: 34
            rightPadding: 30
            font.family: Theme.fontFamily
            font.pixelSize: 13
            placeholderText: T.s("loc.searchph")
            placeholderTextColor: Theme.textSub
            color: Theme.text
            selectionColor: Theme.primary
            selectedTextColor: Theme.primaryText
            selectByMouse: true
            background: Rectangle {
                radius: Theme.radius
                color: Theme.input
                border.width: searchField.activeFocus ? 2 : 1
                border.color: searchField.activeFocus ? Theme.accent : Theme.stroke
            }
            Text {
                anchors.left: parent.left
                anchors.leftMargin: 12
                anchors.verticalCenter: parent.verticalCenter
                text: String.fromCharCode(0xE721)
                font.family: Theme.iconFamily
                font.pixelSize: 14
                color: Theme.textSub
            }
            ToolButton {
                visible: searchField.text.length > 0
                anchors.right: parent.right
                anchors.rightMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                width: 26
                height: 26
                text: "×"
                font.pixelSize: 16
                Accessible.name: T.s("btn.clear")
                contentItem: Text {
                    text: "×"
                    font.pixelSize: 16
                    color: Theme.textSub
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle { radius: 4; color: parent.hovered ? Theme.hover : "transparent" }
                onClicked: searchField.clear()
            }
        }

        ActionButton {
            text: T.s("btn.ping")
            glyph: String.fromCharCode(0xE74A)
            supportsToggle: true
            marked: page.sortByPing
            onClicked: page.sortByPing = !page.sortByPing
        }
        ActionButton {
            text: T.s("btn.measure")
            glyph: String.fromCharCode(0xEC4A)
            enabled: !backend.speedtestRunning
            onClicked: backend.speedtestAll()
        }
        ActionButton {
            text: T.s("loc.favorites")
            glyph: page.favoritesOnly ? String.fromCharCode(0xE735) : String.fromCharCode(0xE734)
            iconOnly: true
            supportsToggle: true
            marked: page.favoritesOnly
            onClicked: page.favoritesOnly = !page.favoritesOnly
        }
        ActionButton {
            text: T.s("btn.best")
            glyph: String.fromCharCode(0xE945)
            onClicked: backend.selectBest()
        }
    }

    Rectangle {
        Layout.fillWidth: true
        visible: backend.speedtestRunning
        implicitHeight: 46
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.stroke

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 8
            spacing: 8
            Text {
                Layout.fillWidth: true
                text: backend.speedtestCurrent || T.s("btn.measure")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 13
                elide: Text.ElideRight
            }
            Text {
                text: backend.speedtestLiveMbps.toFixed(1) + " MB/s"
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 13
                font.weight: Font.DemiBold
            }
            Rectangle {
                Layout.preferredWidth: 74
                Layout.preferredHeight: 4
                radius: 2
                color: Theme.line
                Rectangle {
                    width: parent.width * backend.speedtestProgress
                    height: parent.height
                    radius: parent.radius
                    color: Theme.primary
                }
            }
            Text {
                text: backend.speedtestDone + " / " + backend.speedtestTotal
                color: Theme.textSub
                font.family: Theme.fontFamily
                font.pixelSize: 12
            }
            ActionButton {
                text: T.s("btn.cancel")
                glyph: String.fromCharCode(0xE711)
                iconOnly: true
                onClicked: backend.cancelSpeedtest()
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.stroke

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 1
            spacing: 0

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 36
                visible: page.servers.length > 0
                radius: Math.max(0, Theme.radius - 1)
                bottomLeftRadius: 0
                bottomRightRadius: 0
                color: Theme.surfaceAlt

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    spacing: 10
                    Text {
                        Layout.fillWidth: true
                        text: T.s("btn.server") + "  (" + (page.servers.length === backend.servers.length
                              ? String(page.servers.length) : page.servers.length + " / " + backend.servers.length) + ")"
                        color: Theme.textSub
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.preferredWidth: 58
                        horizontalAlignment: Text.AlignRight
                        text: T.s("btn.ping")
                        color: Theme.textSub
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                    }
                    Text {
                        visible: table.width >= 480
                        Layout.preferredWidth: 70
                        horizontalAlignment: Text.AlignRight
                        text: T.s("loc.speed")
                        color: Theme.textSub
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                    }
                    // Space for the favorite, edit and selection columns in the rows.
                    Item { Layout.preferredWidth: 28 + 28 + 18 + 2 * 10 }
                }

                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: Theme.line
                }
            }

            ListView {
                id: table
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: page.servers.length > 0
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ThinScrollBar {}
                model: page.servers
                delegate: ServerCard {
                    required property var modelData
                    width: ListView.view.width
                    tableRow: true
                    serverId: modelData.id
                    code: modelData.code || ""
                    flag: modelData.flag || ""
                    country: modelData.country
                    city: modelData.city
                    ping: modelData.ping
                    speedMbps: modelData.speedMbps || 0
                    isAwg: modelData.jc !== undefined || modelData.h1 !== undefined || modelData.i1 !== undefined
                    editable: true
                    fav: modelData.fav === true
                    onEdit: {
                        const index = page.shell.serverIndex(modelData.id)
                        if (index >= 0) page.shell.openServerEditor(index)
                    }
                    onFavToggle: {
                        const index = page.shell.serverIndex(modelData.id)
                        if (index >= 0) backend.toggleFavorite(index)
                    }
                    onContext: (gx, gy) => {
                        const point = page.overlayHost.mapFromItem(null, gx, gy)
                        page.shell.openServerCtx(modelData.id, point.x, point.y)
                    }
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: page.servers.length === 0
                ColumnLayout {
                    anchors.centerIn: parent
                    width: Math.min(parent.width - 32, 390)
                    spacing: 6

                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: page.query || page.favoritesOnly ? T.s("loc.notfound") : T.s("loc.empty")
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: 18
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: !page.favoritesOnly || page.query.length > 0
                        text: page.query ? T.s("loc.notfoundq") + searchField.text.trim() + T.s("loc.notfoundtail")
                                         : T.s("loc.emptyhint")
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        color: Theme.textSub
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                    }
                    ActionButton {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.topMargin: 6
                        visible: page.query.length > 0 || page.favoritesOnly
                        text: T.s("btn.reset")
                        onClicked: {
                            searchField.clear()
                            page.favoritesOnly = false
                        }
                    }
                }
            }
        }
    }
}

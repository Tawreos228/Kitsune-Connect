import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import App
import "../shared" as Ui

Flickable {
    id: page
    required property var shell
    readonly property bool connected: backend.status === "connected"
    readonly property bool connecting: backend.status === "connecting"
    readonly property string unavailable: "—"
    contentWidth: width
    contentHeight: dashboard.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ThinScrollBar {}

    onVisibleChanged: if (!visible) serverPopup.close()

    component FieldLabel: Text {
        color: Theme.textSub
        font.family: Theme.fontFamily
        font.pixelSize: 12
        font.weight: Font.DemiBold
    }

    component Metric: Rectangle {
        id: card
        required property string label
        required property string value
        property color valueColor: Theme.text
        radius: Theme.radius
        border.width: 1
        border.color: Theme.stroke
        color: Theme.surface
        implicitHeight: metric.implicitHeight + 28
        ColumnLayout {
            id: metric
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.margins: 14
            anchors.verticalCenter: parent.verticalCenter
            spacing: 5
            FieldLabel { Layout.fillWidth: true; text: card.label; elide: Text.ElideRight }
            Text {
                Layout.fillWidth: true
                text: card.value
                color: card.valueColor
                font.family: Theme.fontFamily
                font.pixelSize: 20
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
        }
    }

    ColumnLayout {
        id: dashboard
        width: page.width
        spacing: page.height < 550 ? 12 : 16

        Ui.PageHeading {
            Layout.fillWidth: true
            title: T.s("page.dashboard")
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: connection.implicitHeight + 36
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.stroke

            ColumnLayout {
                id: connection
                anchors.fill: parent
                anchors.margins: 18
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    Text {
                        Layout.fillWidth: true
                        text: T.s("dash.connection")
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: 18
                        font.weight: Font.Bold
                    }
                    Ui.StatusBadge {
                        label: backend.firewallBlocked ? T.s("statusbar.blocked") : page.connected
                            ? T.s("statusbar.active") : page.connecting ? T.s("statusbar.connecting") : T.s("statusbar.offline")
                        tone: backend.firewallBlocked ? "red" : page.connected ? "green" : page.connecting ? "amber" : "neutral"
                    }
                }

                Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.line }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 16
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        FieldLabel { text: T.s("dash.server") }
                        Button {
                            id: picker
                            objectName: "serverPicker"
                            Layout.fillWidth: true
                            implicitHeight: 40
                            leftPadding: 11
                            rightPadding: 11
                            hoverEnabled: true
                            enabled: !page.connecting
                            text: backend.server || T.s("dash.noServer")
                            onClicked: {
                                if (backend.servers.length) serverPopup.open()
                                else page.shell.currentIndex = 1
                            }
                            contentItem: RowLayout {
                                spacing: 10
                                Ui.ServerFlag {
                                    objectName: "selectedServerFlag"
                                    countryCode: backend.serverFlagCode
                                    visible: ready
                                    Layout.alignment: Qt.AlignVCenter
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: picker.text
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    elide: Text.ElideRight
                                }
                                Text {
                                    text: page.shell.icoChevron
                                    color: Theme.textSub
                                    font.family: Theme.iconFamily
                                    font.pixelSize: 11
                                    rotation: serverPopup.visible ? 180 : 0
                                    Behavior on rotation { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                                }
                            }
                            background: Rectangle {
                                radius: Theme.radius
                                color: picker.hovered ? Theme.hover : Theme.input
                                border.width: picker.visualFocus ? 2 : 1
                                border.color: Theme.stroke
                            }

                            Popup {
                                id: serverPopup
                                objectName: "serverPickerPopup"
                                y: picker.height + 5
                                width: Math.max(picker.width, 290)
                                padding: 6
                                height: Math.min(backend.servers.length * 62 + 12, 316)
                                focus: true
                                closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
                                enter: Transition {
                                    NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.durBase }
                                }
                                exit: Transition {
                                    NumberAnimation { property: "opacity"; to: 0; duration: Theme.durFast }
                                }
                                background: Rectangle {
                                    radius: Theme.radius
                                    color: Theme.surface
                                    border.width: 1
                                    border.color: Theme.stroke
                                }
                                contentItem: ListView {
                                    model: backend.servers
                                    clip: true
                                    spacing: 2
                                    boundsBehavior: Flickable.StopAtBounds
                                    ScrollBar.vertical: ThinScrollBar {}
                                    delegate: ServerCard {
                                        required property var modelData
                                        width: ListView.view.width
                                        serverId: modelData.id
                                        code: modelData.code
                                        flag: modelData.flag || ""
                                        country: modelData.country
                                        city: modelData.city
                                        ping: modelData.ping
                                        isAwg: modelData.jc !== undefined || modelData.h1 !== undefined || modelData.i1 !== undefined
                                        onPicked: serverPopup.close()
                                    }
                                }
                            }
                        }
                    }

                    ColumnLayout {
                        spacing: 6
                        FieldLabel { text: T.s("dash.mode") }
                        ModeSwitch { Layout.preferredHeight: 40 }
                    }

                    ConnectButton { Layout.alignment: Qt.AlignBottom; Layout.preferredHeight: 40 }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Metric {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                label: T.s("dash.latency")
                value: {
                    var ping = page.connected ? backend.ping : page.shell.pingFor(backend.serverId)
                    return ping > 0 ? ping + T.s("units.ms") : page.unavailable
                }
            }
            Metric {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                label: T.s("dash.duration")
                value: page.connected ? page.shell.fmtTime(backend.elapsed) : page.unavailable
            }
            Metric {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                label: T.s("dash.download")
                value: page.connected ? page.shell.fmtTraffic(backend.down) : page.unavailable
                valueColor: page.connected ? Theme.teal : Theme.text
            }
            Metric {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                label: T.s("dash.upload")
                value: page.connected ? page.shell.fmtTraffic(backend.up) : page.unavailable
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: activity.implicitHeight + 32
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.stroke

            ColumnLayout {
                id: activity
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14
                    Text {
                        Layout.fillWidth: true
                        text: T.s("dash.traffic")
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: 18
                        font.weight: Font.Bold
                    }
                    FieldLabel { text: T.s("dash.download"); color: Theme.teal }
                    FieldLabel { text: T.s("dash.upload") }
                }
                Waveform { Layout.fillWidth: true; Layout.preferredHeight: page.height < 550 ? 54 : 82 }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: diagnostics.implicitHeight + 24
            color: Theme.surface
            radius: Theme.radius
            border.width: 1
            border.color: Theme.stroke

            RowLayout {
                id: diagnostics
                anchors.fill: parent
                anchors.margins: 12
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    Text {
                        text: T.s("dash.exit")
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: {
                            var ip = backend.verifyIp || backend.exitIp
                            var location = [backend.verifyCountry, backend.verifyCity, backend.verifyOrg].filter(Boolean).join(" · ")
                            return ip ? ip + (location ? " · " + location : "") : T.s("dash.exitUnknown")
                        }
                        color: Theme.textSub
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        HoverHandler { enabled: !!(backend.verifyIp || backend.exitIp); cursorShape: Qt.PointingHandCursor }
                        TapHandler { enabled: !!(backend.verifyIp || backend.exitIp); onTapped: backend.copyToClipboard(backend.verifyIp || backend.exitIp) }
                    }
                }
                Ui.StatusBadge {
                    visible: backend.verifyStatus !== "idle" && backend.verifyStatus !== "checking"
                    label: T.s("vrf." + backend.verifyStatus)
                    tone: backend.verifyStatus === "match" ? "green" : backend.verifyStatus === "error" || backend.verifyStatus === "off" ? "red" : "amber"
                }
                Ui.ActionButton {
                    text: T.s("btn.ping")
                    glyph: page.shell.icoPing
                    enabled: !backend.pinging && backend.servers.length > 0
                    onClicked: backend.pingAll()
                }
                Ui.ActionButton {
                    text: backend.verifyStatus === "checking" ? T.s("vrf.checking") : T.s("vrf.idle")
                    enabled: backend.verifyStatus !== "checking"
                    onClicked: backend.verifyVpn()
                }
            }
        }
    }
}

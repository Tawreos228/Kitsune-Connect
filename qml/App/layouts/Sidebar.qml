import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import App
import "../shared" as Ui

Rectangle {
    id: sidebar
    required property var shell
    property bool compact: false
    implicitWidth: compact ? 76 : 218
    color: Theme.sidebar
    clip: true

    Rectangle {
        anchors.right: parent.right
        width: 1
        height: parent.height
        color: Theme.stroke
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 72

            RowLayout {
                anchors.verticalCenter: parent.verticalCenter
                x: sidebar.compact ? (parent.width - logo.width) / 2 : 19
                spacing: 11
                Image {
                    id: logo
                    Layout.preferredWidth: 34
                    Layout.preferredHeight: 34
                    sourceSize.width: 64
                    sourceSize.height: 64
                    source: Qt.resolvedUrl("../../../assets/icon.png")
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    TapHandler { onTapped: sidebar.shell.onLogoTap() }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                }
                Text {
                    visible: !sidebar.compact
                    text: "Kitsune"
                    font.family: Theme.fontFamily
                    font.pixelSize: 20
                    font.weight: Font.ExtraBold
                    color: Theme.text
                }
            }
        }

        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.line }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: 12
            Layout.topMargin: 16
            spacing: 4

            Repeater {
                model: sidebar.shell.navModel
                delegate: Button {
                    id: nav
                    required property int index
                    required property var modelData
                    readonly property bool active: sidebar.shell.currentIndex === index
                    readonly property bool updateReady: modelData.key === "nav.settings"
                        && (backend.coreUpdateAvailable || backend.appUpdateAvailable)
                    readonly property color foreground: active ? Theme.primaryText : Theme.textSub
                    Layout.fillWidth: true
                    Layout.maximumWidth: sidebar.width - 24
                    implicitHeight: 44
                    text: T.s(modelData.key)
                    Accessible.name: text
                    hoverEnabled: true
                    padding: sidebar.compact ? 0 : 11
                    onClicked: sidebar.shell.currentIndex = index

                    background: Rectangle {
                        radius: Theme.radius
                        color: nav.active ? Theme.primary : nav.hovered ? Theme.hover : "transparent"
                        border.width: nav.visualFocus ? 2 : 0
                        border.color: Theme.textSub
                    }

                    contentItem: Item {
                        RowLayout {
                            anchors.fill: parent
                            spacing: 10
                            Text {
                                Layout.fillWidth: sidebar.compact
                                Layout.preferredWidth: 22
                                horizontalAlignment: Text.AlignHCenter
                                text: nav.modelData.icon
                                font.family: Theme.iconFamily
                                font.pixelSize: 17
                                color: nav.foreground
                            }
                            Text {
                                visible: !sidebar.compact
                                Layout.fillWidth: true
                                text: nav.text
                                elide: Text.ElideRight
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                                color: nav.foreground
                            }
                            Text {
                                visible: !sidebar.compact && nav.active && !nav.updateReady
                                text: "›"
                                font.pixelSize: 20
                                color: nav.foreground
                            }
                        }
                        Rectangle {
                            visible: nav.updateReady
                            anchors.right: parent.right
                            anchors.rightMargin: sidebar.compact ? 7 : 0
                            anchors.verticalCenter: parent.verticalCenter
                            width: 6; height: 6; radius: 3
                            color: nav.active ? Theme.primaryText : Theme.amber
                        }
                    }
                    ToolTip.visible: sidebar.compact && hovered
                    ToolTip.text: text
                }
            }
        }

        Item { Layout.fillHeight: true }
        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.line }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: 12
            spacing: 10
            ThemeToggle {
                Layout.alignment: sidebar.compact ? Qt.AlignHCenter : Qt.AlignLeft
                compact: sidebar.compact
                unlocked: sidebar.shell.themeUnlocked
            }
            Ui.StatusBadge {
                visible: !sidebar.compact
                label: backend.firewallBlocked ? T.s("statusbar.blocked")
                    : backend.status === "connected" ? T.s("statusbar.active")
                    : backend.status === "connecting" ? T.s("statusbar.connecting") : T.s("statusbar.offline")
                tone: backend.firewallBlocked ? "red" : backend.status === "connected" ? "green"
                    : backend.status === "connecting" ? "amber" : "neutral"
            }
        }
    }
}

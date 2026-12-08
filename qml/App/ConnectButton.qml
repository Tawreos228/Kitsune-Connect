import QtQuick
import QtQuick.Controls.Basic
import App

Button {
    id: root

    readonly property bool blocked: backend.firewallBlocked
    readonly property bool connecting: backend.status === "connecting"
    readonly property bool connected: backend.status === "connected"
    readonly property bool primaryAction: !connected && !connecting && !blocked
    readonly property color foreground: primaryAction ? Theme.primaryText
                                                    : blocked ? Theme.amber : Theme.text

    implicitWidth: Math.max(184, labelRow.implicitWidth + leftPadding + rightPadding)
    implicitHeight: 44
    scale: down ? 0.98 : 1
    Behavior on scale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }
    horizontalPadding: 16
    text: blocked ? T.s("btn.unblock")
        : connected ? T.s("btn.disconnect")
        : connecting ? T.s("btn.cancel")
        : T.s("btn.connect")
    onClicked: backend.toggle()

    contentItem: Item {
        implicitWidth: labelRow.implicitWidth
        implicitHeight: labelRow.implicitHeight
        Row {
            id: labelRow
            anchors.centerIn: parent
            spacing: 9

            BusyIndicator {
                anchors.verticalCenter: parent.verticalCenter
                width: 16
                height: 16
                visible: root.connecting
                running: visible && root.visible
                palette.dark: root.foreground
            }

            Text {
                anchors.verticalCenter: parent.verticalCenter
                visible: !root.connecting
                text: String.fromCharCode(root.blocked ? 0xE785 : 0xE7E8)
                color: root.foreground
                font.family: Theme.iconFamily
                font.pixelSize: 16
            }

            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: root.text
                color: root.foreground
                font.family: Theme.fontFamily
                font.pixelSize: 14
                font.weight: Font.DemiBold
            }
        }
    }

    background: Rectangle {
        radius: Theme.radius
        color: root.primaryAction ? (root.hovered || root.down ? Theme.primaryHover : Theme.primary)
             : root.blocked ? Theme.amberBg
             : root.hovered || root.down ? Theme.hover : Theme.surface
        border.width: root.visualFocus ? 2 : 1
        border.color: root.visualFocus ? Theme.textSub
                    : root.primaryAction ? color
                    : root.blocked ? Theme.amber
                    : root.hovered ? Theme.textSub : Theme.stroke
        Behavior on color { ColorAnimation { duration: Theme.durFast } }
    }

    HoverHandler { cursorShape: Qt.PointingHandCursor }
}

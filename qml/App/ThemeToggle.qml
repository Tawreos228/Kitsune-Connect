import QtQuick
import QtQuick.Controls.Basic
import App

Item {
    id: root
    property bool unlocked: false
    property bool compact: false
    readonly property string scheme: Theme.scheme
    readonly property var choices: unlocked ? ["light", "dark", "kitsune"] : ["light", "dark"]
    readonly property string nextScheme: choices[(choices.indexOf(scheme) + 1) % choices.length]
    implicitWidth: compact ? 37 : choices.length * 31 + 6
    implicitHeight: 34

    Rectangle {
        anchors.fill: parent
        radius: Theme.radius
        color: Theme.input
        border.width: 1
        border.color: Theme.stroke
    }

    Rectangle {
        x: 3 + (root.compact ? 0 : Math.max(0, root.choices.indexOf(root.scheme)) * 31)
        anchors.verticalCenter: parent.verticalCenter
        width: 31
        height: 28
        radius: Theme.radius - 3
        color: Theme.primary
        Behavior on x { NumberAnimation { duration: 230; easing.type: Easing.OutCubic } }
    }

    Row {
        anchors.centerIn: parent
        Repeater {
            model: root.compact ? [root.scheme] : root.choices
            delegate: ToolButton {
                id: option
                required property string modelData
                readonly property bool active: root.scheme === modelData
                width: 31
                height: 28
                text: T.s("theme." + (root.compact ? root.nextScheme : modelData))
                Accessible.checkable: !root.compact
                Accessible.checked: !root.compact && active
                ToolTip.visible: hovered
                ToolTip.delay: 450
                ToolTip.text: text
                onClicked: Theme.scheme = root.compact ? root.nextScheme : modelData

                contentItem: Text {
                    text: option.modelData === "kitsune" ? "🦊"
                        : String.fromCharCode(option.modelData === "light" ? 0xE706 : 0xE708)
                    font.family: option.modelData === "kitsune" ? "Segoe UI Emoji" : Theme.iconFamily
                    font.pixelSize: 16
                    color: option.active ? Theme.primaryText : Theme.textSub
                    Behavior on color { ColorAnimation { duration: Theme.durFast } }
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }

                background: Rectangle {
                    radius: Theme.radius - 3
                    color: !option.active && option.hovered ? Theme.hover : "transparent"
                    border.width: option.visualFocus ? 1 : 0
                    border.color: option.active ? Theme.primaryText : Theme.textSub
                }

                HoverHandler { cursorShape: Qt.PointingHandCursor }
            }
        }
    }
}

import QtQuick
import QtQuick.Controls.Basic
import App

Button {
    id: control
    property string glyph: ""
    property bool primary: false
    property bool iconOnly: false
    property bool supportsToggle: false
    property bool marked: false
    readonly property bool emphasized: primary || marked
    readonly property color foreground: emphasized ? Theme.primaryText : Theme.text
    Accessible.name: text
    Accessible.checkable: supportsToggle
    Accessible.checked: marked
    ToolTip.visible: iconOnly && hovered
    ToolTip.text: text
    hoverEnabled: true
    implicitHeight: 40
    implicitWidth: iconOnly ? implicitHeight : label.implicitWidth + leftPadding + rightPadding
    leftPadding: 10
    rightPadding: 10
    topPadding: 8
    bottomPadding: 8
    opacity: enabled ? 1 : 0.58
    scale: down ? 0.98 : 1
    Behavior on scale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }

    contentItem: Item {
        implicitWidth: label.implicitWidth
        implicitHeight: label.implicitHeight
        Row {
            id: label
            anchors.centerIn: parent
            spacing: 7
            Text {
                anchors.verticalCenter: parent.verticalCenter
                visible: control.glyph.length > 0
                text: control.glyph
                color: control.emphasized ? Theme.primaryText : Theme.textSub
                font.family: Theme.iconFamily
                font.pixelSize: 15
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                visible: !control.iconOnly
                text: control.text
                color: control.foreground
                font.family: Theme.fontFamily
                font.pixelSize: 13
                font.weight: Font.DemiBold
            }
        }
    }

    background: Rectangle {
        radius: Theme.radius
        color: control.emphasized
            ? (control.hovered || control.down ? Theme.primaryHover : Theme.primary)
            : (control.hovered || control.down ? Theme.hover : Theme.surface)
        border.width: control.visualFocus ? 2 : 1
        border.color: control.visualFocus ? Theme.textSub : (control.emphasized ? color : Theme.stroke)
    }
}

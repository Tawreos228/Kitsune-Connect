import QtQuick
import App

Item {
    id: root
    property bool checked: false
    signal toggled(bool value)

    implicitWidth: 42
    implicitHeight: 24
    activeFocusOnTab: true

    Accessible.role: Accessible.CheckBox
    Accessible.checked: checked
    Accessible.onPressAction: change()
    Keys.onSpacePressed: change()
    Keys.onReturnPressed: change()

    function change() { toggled(!checked) }

    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: root.checked ? Theme.primary : Theme.surfaceAlt
        border.width: 1
        border.color: root.activeFocus ? Theme.textSub : root.checked ? Theme.primary : Theme.strokeHi
        Behavior on color { ColorAnimation { duration: Theme.durBase } }

        Rectangle {
            width: parent.height - 6
            height: parent.height - 6
            radius: height / 2
            y: 3
            x: root.checked ? parent.width - width - 3 : 3
            color: root.checked ? Theme.primaryText : Theme.textSub
            Behavior on x { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
        }
    }

    TapHandler { onTapped: root.change() }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}

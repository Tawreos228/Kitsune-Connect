import QtQuick
import QtQuick.Controls.Basic
import App

Item {
    id: root
    property var options: []
    property int currentIndex: 0
    signal selected(int index)

    implicitHeight: 34
    implicitWidth: Math.max(64, options.length * 64)

    Rectangle {
        anchors.fill: parent
        radius: Theme.radius
        color: Theme.input
        border.width: 1
        border.color: Theme.stroke
    }

    Row {
        id: segments
        anchors.fill: parent
        anchors.margins: 3
        Repeater {
            model: root.options
            delegate: Button {
                id: segment
                required property int index
                required property string modelData
                readonly property bool active: root.currentIndex === index
                width: segments.width / Math.max(1, root.options.length)
                height: segments.height
                padding: 5
                text: modelData
                Accessible.checkable: true
                Accessible.checked: active
                onClicked: root.selected(index)

                contentItem: Text {
                    text: segment.text
                    color: segment.active ? Theme.primaryText
                         : segment.hovered ? Theme.text : Theme.textSub
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }

                background: Rectangle {
                    radius: Theme.radius - 3
                    color: segment.active ? Theme.primary : segment.hovered ? Theme.hover : "transparent"
                    border.width: segment.visualFocus ? 1 : 0
                    border.color: segment.active ? Theme.primaryText : Theme.textSub
                }

                HoverHandler { cursorShape: Qt.PointingHandCursor }
            }
        }
    }
}

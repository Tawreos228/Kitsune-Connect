import QtQuick
import QtQuick.Layouts
import App

// Строка настройки: иконка + название (+подпись) + контрол справа (слот `control`).
Item {
    id: row
    implicitHeight: Math.max(56, info.implicitHeight + 20, holder.implicitHeight + 16)
    property string glyph: ""
    property string label: ""
    property string sub: ""
    property alias control: holder.data

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        spacing: 12

        Text {
            Layout.alignment: Qt.AlignVCenter
            text: row.glyph
            font.family: Theme.iconFamily
            font.pixelSize: 16
            color: Theme.textSub
            visible: row.glyph.length > 0
        }

        ColumnLayout {
            id: info
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.alignment: Qt.AlignVCenter
            spacing: 3
            Text {
                Layout.fillWidth: true
                text: row.label
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 14
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
            }
            Text {
                text: row.sub
                visible: row.sub.length > 0
                color: Theme.textSub
                font.family: Theme.fontFamily
                font.pixelSize: 12
                Layout.fillWidth: true
                wrapMode: Text.Wrap
            }
        }

        Item {
            id: holder
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: childrenRect.width
            implicitHeight: childrenRect.height
        }
    }
}

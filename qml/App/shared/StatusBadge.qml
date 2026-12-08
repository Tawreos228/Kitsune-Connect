import QtQuick
import QtQuick.Layouts
import App

Rectangle {
    id: badge
    required property string label
    property string tone: "neutral"
    property bool indicator: true
    readonly property color foreground: tone === "green" ? Theme.green
        : tone === "amber" ? Theme.amber : tone === "red" ? Theme.red : Theme.textSub

    implicitWidth: badgeRow.implicitWidth + 18
    implicitHeight: 26
    radius: Theme.radius
    color: tone === "green" ? Theme.greenBg : tone === "amber" ? Theme.amberBg
        : tone === "red" ? Theme.redBg : Theme.surfaceAlt

    RowLayout {
        id: badgeRow
        anchors.centerIn: parent
        spacing: 7
        Rectangle {
            visible: badge.indicator
            implicitWidth: 6
            implicitHeight: 6
            radius: 3
            color: badge.foreground
        }
        Text {
            text: badge.label
            color: badge.foreground
            font.family: Theme.fontFamily
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
    }
}

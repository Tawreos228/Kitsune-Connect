import QtQuick
import App

Rectangle {
    id: flag
    property string countryCode: ""
    property string fallbackText: ""
    readonly property bool ready: flagImage.status === Image.Ready
    implicitWidth: 22
    implicitHeight: 15
    radius: 3
    clip: true
    color: Theme.surfaceAlt
    border.width: ready ? 0 : 1
    border.color: Theme.stroke

    Image {
        id: flagImage
        anchors.fill: parent
        visible: flag.ready
        source: /^[a-z]{2}$/i.test(flag.countryCode)
            ? Qt.resolvedUrl("../../../assets/flags/" + flag.countryCode.toLowerCase() + ".svg") : ""
        fillMode: Image.PreserveAspectCrop
        sourceSize: Qt.size(66, 45)
        asynchronous: true
    }

    Text {
        anchors.centerIn: parent
        text: flag.fallbackText
        visible: !flag.ready
        color: Theme.textSub
        font.family: Theme.fontFamily
        font.pixelSize: 10
        font.weight: Font.DemiBold
    }
}

import QtQuick
import App

Text {
    property alias title: heading.text
    id: heading
    color: Theme.text
    font.family: Theme.fontFamily
    font.pixelSize: 30
    font.weight: Font.ExtraBold
    elide: Text.ElideRight
}

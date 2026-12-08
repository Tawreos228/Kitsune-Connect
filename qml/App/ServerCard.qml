import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import App
import "shared" as Ui

Item {
    id: card
    height: 56
    activeFocusOnTab: true

    property string code
    property string serverId
    property string flag: ""
    property string country
    property string city
    property int ping
    property real speedMbps: 0
    property bool isAwg: false
    property bool editable: false
    property bool tableRow: false
    property int rowIndex: -1
    property bool fav: false

    readonly property bool selected: serverId !== "" && backend.serverId === serverId
    readonly property color pingColor: ping < 0 || ping >= 500 ? Theme.red
                                      : ping >= 250 ? Theme.amber
                                      : ping > 0 ? Theme.green : Theme.textMuted
    signal picked()
    signal edit()
    signal favToggle()
    signal context(real gx, real gy)

    Accessible.role: Accessible.RadioButton
    Accessible.name: city.length > 0 ? country + ", " + city : country
    Accessible.checked: selected
    Accessible.onPressAction: choose()
    Keys.onSpacePressed: choose()
    Keys.onReturnPressed: choose()
    Keys.onEnterPressed: choose()

    function choose() {
        backend.selectServer(serverId)
        picked()
    }

    component RowAction: ToolButton {
        id: action
        property string glyph
        property color glyphColor: Theme.textSub
        implicitWidth: 28
        implicitHeight: 28
        contentItem: Text {
            text: action.glyph
            font.family: Theme.iconFamily
            font.pixelSize: 14
            color: action.hovered || action.visualFocus ? Theme.text : action.glyphColor
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: Theme.radius - 2
            color: action.down || action.hovered ? Theme.hover : "transparent"
            border.width: action.visualFocus ? 1 : 0
            border.color: Theme.textSub
        }
        ToolTip.visible: hovered
        ToolTip.delay: 450
        ToolTip.text: text
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }

    Rectangle {
        anchors.fill: parent
        radius: card.tableRow ? 0 : Theme.radius
        color: rowPointer.pressed || card.selected ? Theme.surfaceAlt
             : rowHover.hovered ? Theme.hover : Theme.surface
        border.width: card.activeFocus || !card.tableRow ? 1 : 0
        border.color: card.activeFocus ? Theme.textSub : Theme.stroke
        Behavior on color { ColorAnimation { duration: Theme.durFast } }
    }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        visible: card.tableRow
        height: 1
        color: Theme.line
    }

    HoverHandler { id: rowHover; cursorShape: Qt.PointingHandCursor }
    MouseArea {
        id: rowPointer
        anchors.fill: parent
        acceptedButtons: card.editable ? Qt.LeftButton | Qt.RightButton : Qt.LeftButton
        onClicked: mouse => {
            if (mouse.button === Qt.RightButton) {
                var point = card.mapToItem(null, mouse.x, mouse.y)
                card.context(point.x, point.y)
            } else {
                card.choose()
            }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: 10

        Ui.ServerFlag {
            Layout.alignment: Qt.AlignVCenter
            Layout.preferredWidth: 26
            Layout.preferredHeight: 18
            countryCode: card.flag.length > 0 ? card.code : ""
            fallbackText: card.code
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 2
            Text {
                Layout.fillWidth: true
                text: card.country
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 14
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    Layout.fillWidth: true
                    text: card.city
                    color: Theme.textSub
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                Rectangle {
                    visible: card.isAwg
                    implicitWidth: awgLabel.implicitWidth + 10
                    implicitHeight: 17
                    radius: 4
                    color: Theme.surfaceAlt
                    border.width: 1
                    border.color: Theme.stroke
                    Text {
                        id: awgLabel
                        anchors.centerIn: parent
                        text: "AWG"
                        color: Theme.textSub
                        font.family: Theme.fontFamily
                        font.pixelSize: 9
                        font.weight: Font.DemiBold
                    }
                }
            }
        }

        Text {
            Layout.preferredWidth: 58
            horizontalAlignment: Text.AlignRight
            text: card.ping > 0 ? (card.ping + " ms") : "—"
            color: card.pingColor
            font.family: Theme.fontFamily
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }

        Text {
            Layout.preferredWidth: 70
            visible: card.tableRow ? card.width >= 480 : card.speedMbps > 0 && card.width >= 320
            horizontalAlignment: Text.AlignRight
            text: card.speedMbps > 0 ? card.speedMbps.toFixed(1) + " MB/s" : "—"
            color: Theme.textSub
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }

        RowAction {
            visible: card.editable
            text: T.s(card.fav ? "loc.fav.remove" : "loc.fav.add")
            glyph: String.fromCharCode(card.fav ? 0xE735 : 0xE734)
            glyphColor: card.fav ? Theme.amber : Theme.textSub
            onClicked: card.favToggle()
        }

        RowAction {
            visible: card.editable
            text: T.s("btn.edit")
            glyph: String.fromCharCode(0xE70F)
            onClicked: card.edit()
        }

        Rectangle {
            Layout.preferredWidth: 18
            Layout.preferredHeight: 18
            radius: 4
            color: card.selected ? Theme.primary : "transparent"
            border.width: card.selected ? 0 : 1
            border.color: Theme.strokeHi
            Text {
                anchors.centerIn: parent
                text: String.fromCharCode(0xE73E)
                visible: card.selected
                color: Theme.primaryText
                font.family: Theme.iconFamily
                font.pixelSize: 11
            }
        }
    }
}

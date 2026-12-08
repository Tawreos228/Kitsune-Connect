pragma Singleton
import QtQuick

QtObject {
    property string scheme: "dark"
    readonly property bool dark: scheme !== "light"
    readonly property bool kitsune: scheme === "kitsune"

    property color bg: kitsune ? "#1A1220" : dark ? "#101216" : "#F7F8FA"
    property color sidebar: kitsune ? "#140E1C" : dark ? "#111315" : "#FFFFFF"
    property color surface: kitsune ? "#241A30" : dark ? "#191C22" : "#FFFFFF"
    property color surfaceAlt: kitsune ? "#322543" : dark ? "#24272B" : "#F3F5F7"
    property color input: kitsune ? "#21172B" : dark ? "#191B1E" : "#FFFFFF"
    property color hover: kitsune ? "#2C2139" : dark ? "#23262A" : "#F4F6F8"
    property color stroke: kitsune ? "#3C2E48" : dark ? "#303338" : "#E3E6EB"
    property color line: kitsune ? "#31233B" : dark ? "#26292D" : "#EDF0F3"
    property color strokeHi: kitsune ? "#604C71" : dark ? "#49515C" : "#BAC2CE"
    property color shadow: Qt.rgba(0, 0, 0, dark ? 0.48 : 0.14)

    property color text: kitsune ? "#FFF7FF" : dark ? "#F0F0F0" : "#15171C"
    property color textSub: kitsune ? "#CBBBD5" : dark ? "#A4ADBA" : "#626976"
    property color textMuted: kitsune ? "#AD98BB" : dark ? "#8A93A3" : "#687385"

    property color primary: kitsune ? "#FF7A2F" : dark ? "#EEEEEE" : "#111111"
    property color primaryText: kitsune ? "#291222" : dark ? "#17191B" : "#FFFFFF"
    property color primaryHover: kitsune ? "#FF9A5F" : dark ? "#D5D8DC" : "#30343A"
    readonly property color accent: primary
    property color accentSoft: kitsune ? "#462A38" : surfaceAlt

    property color green: kitsune ? "#7CE3B4" : dark ? "#A4C8B5" : "#32694F"
    property color greenBg: kitsune ? "#263F39" : dark ? "#23322B" : "#E7F1EA"
    property color amber: kitsune ? "#FFD096" : dark ? "#D8C094" : "#816023"
    property color amberBg: kitsune ? "#422D31" : dark ? "#332D24" : "#F7F0E2"
    property color red: kitsune ? "#FFAABD" : dark ? "#E0A1A1" : "#A33939"
    property color redBg: kitsune ? "#462737" : dark ? "#38282B" : "#FAEAEA"
    readonly property color teal: kitsune ? "#C77DFF" : green
    readonly property color waveIdle: strokeHi

    readonly property int radius: 8
    readonly property int radiusLg: 12
    readonly property int gap: 12
    readonly property int pad: 28
    readonly property string fontFamily: "Segoe UI"
    readonly property string iconFamily: Qt.fontFamilies().indexOf("Segoe Fluent Icons") >= 0
        ? "Segoe Fluent Icons" : "Segoe MDL2 Assets"
    readonly property int durFast: 130
    readonly property int durBase: 180
    readonly property int durSlow: 260

    component PaletteMotion: ColorAnimation {
        duration: 230
        easing.type: Easing.InOutCubic
    }

    Behavior on bg { PaletteMotion {} }
    Behavior on sidebar { PaletteMotion {} }
    Behavior on surface { PaletteMotion {} }
    Behavior on surfaceAlt { PaletteMotion {} }
    Behavior on input { PaletteMotion {} }
    Behavior on hover { PaletteMotion {} }
    Behavior on stroke { PaletteMotion {} }
    Behavior on line { PaletteMotion {} }
    Behavior on strokeHi { PaletteMotion {} }
    Behavior on shadow { PaletteMotion {} }
    Behavior on text { PaletteMotion {} }
    Behavior on textSub { PaletteMotion {} }
    Behavior on textMuted { PaletteMotion {} }
    Behavior on primary { PaletteMotion {} }
    Behavior on primaryText { PaletteMotion {} }
    Behavior on primaryHover { PaletteMotion {} }
    Behavior on accentSoft { PaletteMotion {} }
    Behavior on green { PaletteMotion {} }
    Behavior on greenBg { PaletteMotion {} }
    Behavior on amber { PaletteMotion {} }
    Behavior on amberBg { PaletteMotion {} }
    Behavior on red { PaletteMotion {} }
    Behavior on redBg { PaletteMotion {} }
}

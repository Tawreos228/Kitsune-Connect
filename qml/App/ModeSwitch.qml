import QtQuick
import App

Segmented {
    implicitWidth: 152
    options: [T.s("mode.proxy"), T.s("mode.tun")]
    currentIndex: backend.mode === "tun" ? 1 : 0
    onSelected: index => backend.setMode(index === 1 ? "tun" : "proxy")
}

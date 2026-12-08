import QtQuick
import App

Canvas {
    id: graph
    implicitHeight: 96
    antialiasing: true

    property bool active: backend.status === "connected"
    onActiveChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    Connections {
        target: backend
        function onStatsChanged() {
            if (graph.active && graph.visible)
                graph.requestPaint()
        }
    }

    Connections {
        target: Theme
        function onSchemeChanged() { graph.requestPaint() }
    }

    onVisibleChanged: {
        if (visible)
            requestPaint()
    }

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()

        var margin = 6
        var w = Math.max(0, width - margin * 2)
        var h = Math.max(0, height - margin * 2)
        var bottom = margin + h
        ctx.beginPath()
        for (var line = 0; line < 4; line++) {
            var y = margin + line * h / 3
            ctx.moveTo(margin, y)
            ctx.lineTo(margin + w, y)
        }
        ctx.strokeStyle = Theme.stroke
        ctx.lineWidth = 1
        ctx.stroke()
        if (!active)
            return

        var down = backend.trafficHistDown
        var up = backend.trafficHistUp
        if (!down || !up)
            return
        var peak = 0.05
        for (var i = 0; i < down.length; i++)
            peak = Math.max(peak, down[i])
        for (var j = 0; j < up.length; j++)
            peak = Math.max(peak, up[j])

        function drawSeries(samples, color) {
            if (samples.length < 2)
                return
            var step = w / (samples.length - 1)
            ctx.beginPath()
            ctx.moveTo(margin, bottom - samples[0] / peak * h)
            for (var index = 1; index < samples.length; index++)
                ctx.lineTo(margin + index * step, bottom - samples[index] / peak * h)
            ctx.lineWidth = 1.5
            ctx.lineJoin = "round"
            ctx.strokeStyle = color
            ctx.stroke()
        }
        drawSeries(up, Theme.textSub)
        drawSeries(down, Theme.teal)
    }
}

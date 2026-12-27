import QtQuick
import QtQuick.Shapes
import qs.Commons
import qs.Commons as Commons

// Radial format picker. Its text comes in from Catcher.qml, translated.
// Segment 0 is centred at 12 o'clock, segments run clockwise. The ring is a dial,
// not a line of text, so it is the same in right-to-left languages; only the tab
// bar below it is mirrored, in what it draws and in modeAt().
Item {
    id: root

    property var segments: []
    property string title: ""
    property var modes: []
    property string currentMode: "convert"
    property int hoveredIndex: -1
    property real outerRadius: Style.space(200)
    property real innerRadius: Style.space(88)
    property color accent: "#4a9eff"
    // Text and outlines drawn on the accent: fixed dark, so they stay readable
    // on light themes too (theme background on blue is ~2.5:1 there).
    property color accentInk: "#0b0f14"
    property color background: Commons.Color.background
    property color foreground: Commons.Color.foreground
    property color dim: Commons.Color.muted
    property string fontFamily: Style.font.family

    signal activated(int index)

    readonly property int count: segments ? segments.length : 0
    readonly property real stepDeg: count > 0 ? 360 / count : 360
    readonly property real gapDeg: count > 1 ? 2.5 : 0
    // The ring sits in the top square; the tab bar hangs below it.
    readonly property real cx: width / 2
    readonly property real cy: width / 2
    readonly property real tabBarHeight: Style.space(64)
    implicitHeight: width + tabBarHeight
    readonly property real ringMid: (outerRadius + innerRadius) / 2
    readonly property real labelSize: {
        const base = Style.fontPx(1.25);
        if (count <= 8) return base;
        return Math.max(Style.font.bodySmall, Math.round(base * 8 / count));
    }

    // A segment's label; the dots say it asks for settings first.
    function labelOf(segment) {
        if (!segment) return "";
        return (segment.label ?? segment.id ?? "") + (segment.ask === true ? "…" : "");
    }

    function indexAt(x, y) {
        if (count <= 0) return -1;
        const dx = x - cx;
        const dy = y - cy;
        const r = Math.sqrt(dx * dx + dy * dy);
        if (r < innerRadius || r > outerRadius + Style.space(40)) return -1;
        // angle clockwise from 12 o'clock, 0..360
        let a = Math.atan2(dx, -dy) * 180 / Math.PI;
        if (a < 0) a += 360;
        // segment i is centred at i*stepDeg, so shift by half a step
        let idx = Math.floor((a + stepDeg / 2) / stepDeg);
        if (idx >= count) idx = 0;
        return idx;
    }

    function setPointer(x, y) {
        hoveredIndex = indexAt(x, y);
    }

    function step(delta) {
        if (count <= 0) return;
        if (hoveredIndex < 0) {
            hoveredIndex = 0;
            return;
        }
        hoveredIndex = ((hoveredIndex + delta) % count + count) % count;
    }

    function activate() {
        if (hoveredIndex >= 0 && hoveredIndex < count)
            activated(hoveredIndex);
    }

    // Segment ring
    Repeater {
        model: root.count

        delegate: Shape {
            id: seg
            required property int index
            readonly property bool hovered: root.hoveredIndex === index
            readonly property real startA: -90 + index * root.stepDeg - root.stepDeg / 2 + root.gapDeg / 2
            readonly property real sweepA: root.stepDeg - root.gapDeg
            readonly property real endRad: (startA + sweepA) * Math.PI / 180

            // The ring's square, so the hover scale grows about the ring centre
            // and not the centre of the whole item (which includes the tab bar).
            width: root.width
            height: root.width
            preferredRendererType: Shape.CurveRenderer
            scale: hovered ? 1.07 : 1.0
            Behavior on scale { NumberAnimation { duration: Style.duration(90); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }

            ShapePath {
                strokeWidth: -1
                fillColor: seg.hovered ? root.accent : Util.alpha(root.background, 0.88)
                Behavior on fillColor { ColorAnimation { duration: Style.duration(90) } }

                PathAngleArc {
                    centerX: root.cx; centerY: root.cy
                    radiusX: root.outerRadius; radiusY: root.outerRadius
                    startAngle: seg.startA
                    sweepAngle: seg.sweepA
                }
                PathLine {
                    x: root.cx + root.innerRadius * Math.cos(seg.endRad)
                    y: root.cy + root.innerRadius * Math.sin(seg.endRad)
                }
                // moveToStart defaults to true, which would start a new subpath
                // and close the outer arc as a triangle instead of a ring slice.
                PathAngleArc {
                    moveToStart: false
                    centerX: root.cx; centerY: root.cy
                    radiusX: root.innerRadius; radiusY: root.innerRadius
                    startAngle: seg.startA + seg.sweepA
                    sweepAngle: -seg.sweepA
                }
            }
        }
    }

    // Segment labels
    Repeater {
        model: root.count

        delegate: Text {
            id: lbl
            required property int index
            readonly property bool hovered: root.hoveredIndex === index
            readonly property real ang: (-90 + index * root.stepDeg) * Math.PI / 180
            readonly property real rr: root.ringMid * (hovered ? 1.07 : 1.0)

            x: root.cx + rr * Math.cos(ang) - width / 2
            y: root.cy + rr * Math.sin(ang) - height / 2
            // Wrap long labels ("Extract audio") onto two lines rather than
            // cutting them; the width is what fits inside one segment.
            width: Math.max(Style.space(40), Math.min(root.outerRadius - root.innerRadius - Style.space(16),
                                         2 * root.ringMid * Math.sin(Math.PI / Math.max(2, root.count)) - Style.space(10)))
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter
            lineHeight: 0.95
            text: root.labelOf(root.segments[index])
            textFormat: Text.PlainText
            color: hovered ? root.accentInk : root.foreground
            font.family: root.fontFamily
            font.pixelSize: root.labelSize
            font.bold: hovered
        }
    }

    // Centre disc
    Rectangle {
        width: root.innerRadius * 2 - Style.space(14)
        height: width
        radius: width / 2
        x: root.cx - width / 2
        y: root.cy - height / 2
        color: Util.alpha(root.background, 0.94)
        border.width: Style.spacing.hairline
        border.color: Util.alpha(root.dim, 0.5)

        Column {
            anchors.centerIn: parent
            spacing: Style.space(4)
            width: parent.width - Style.space(16)

            readonly property var hovered: root.hoveredIndex >= 0 ? root.segments[root.hoveredIndex] : null

            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                text: parent.hovered ? root.labelOf(parent.hovered) : root.title
                textFormat: Text.PlainText
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: parent.hovered ? Style.fontPx(1.667) : Style.font.heading
                font.bold: true
            }

            // What the hovered segment does, or how to cancel.
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 4
                elide: Text.ElideRight
                text: parent.hovered ? (parent.hovered.description ?? "") : root.idleHint
                textFormat: Text.PlainText
                color: root.foreground
                opacity: 0.75
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                visible: text.length > 0
            }
        }
    }

    property string idleHint: ""
    property string tabHint: ""

    // --- tab bar --------------------------------------------------------------

    readonly property real tabWidth: modes && modes.length ? Math.min(Style.space(140), (width - Style.space(16)) / modes.length) : 0
    readonly property real tabsX: (width - tabWidth * (modes ? modes.length : 0)) / 2
    readonly property real tabsY: cy + outerRadius + Style.space(16)
    readonly property real tabHeight: Style.space(34)
    readonly property real tabGap: Style.space(6)
    readonly property bool mirrored: Commons.I18n.rightToLeft

    // Index into modes of the tab under (x, y), or -1.
    function modeAt(x, y) {
        // One wheel draws no tab bar, so there is nothing to hit below the ring.
        if (!modes || modes.length < 2 || y < tabsY || y > tabsY + tabHeight) return -1
        const i = Math.floor((x - tabsX) / tabWidth)
        if (i < 0 || i >= modes.length) return -1
        return mirrored ? modes.length - 1 - i : i
    }

    // Each tab is drawn a gap narrower than its hit cell, centred in it.
    Row {
        LayoutMirroring.enabled: root.mirrored
        LayoutMirroring.childrenInherit: true
        x: root.tabsX + root.tabGap / 2
        y: root.tabsY
        spacing: root.tabGap
        visible: root.modes && root.modes.length > 1

        Repeater {
            model: root.modes ? root.modes.length : 0
            delegate: Rectangle {
                required property int index
                readonly property var m: root.modes[index]
                readonly property bool current: m && m.id === root.currentMode
                width: root.tabWidth - root.tabGap
                height: root.tabHeight
                radius: height / 2
                color: current ? root.accent : Util.alpha(root.background, 0.94)
                border.width: Style.spacing.hairline
                border.color: current ? root.accent : Util.alpha(root.dim, 0.6)

                Row {
                    anchors.centerIn: parent
                    spacing: Style.space(6)
                    // The key that opens this wheel, as a small keycap; none when it is off
                    Rectangle {
                        visible: keyText.text !== ""
                        anchors.verticalCenter: parent.verticalCenter
                        width: keyText.implicitWidth + Style.space(10)
                        height: Style.space(18)
                        radius: Style.space(4)
                        color: "transparent"
                        border.width: Style.spacing.hairline
                        border.color: current ? root.accentInk : root.dim
                        Text {
                            id: keyText
                            anchors.centerIn: parent
                            text: m ? m.key : ""
                            textFormat: Text.PlainText
                            color: current ? root.accentInk : root.foreground
                            font.family: root.fontFamily
                            font.pixelSize: Style.font.bodySmall
                        }
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: m ? m.label : ""
                        textFormat: Text.PlainText
                        color: current ? root.accentInk : root.foreground
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.subtitle
                        font.bold: current
                    }
                }
            }
        }
    }

    Text {
        x: 0
        width: root.width
        y: root.tabsY + root.tabHeight + root.tabGap
        horizontalAlignment: Text.AlignHCenter
        visible: root.modes && root.modes.length > 1
        text: root.tabHint
        textFormat: Text.PlainText
        color: root.foreground
        opacity: 0.7
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
    }
}

import QtQuick
import qs.Commons
import qs.Commons as Commons

// Real-time PipeWire audio visualizer:
// - "bars": 20 logarithmic spectrum bars with peak-hold caps + click/drag seeking
// - "vu":   20-segment Stereo L/R VU meter with peak-hold and clip indicators
// - "off":  collapsed (0px height, 0% CPU)
Item {
  id: root

  property QtObject bar: null
  property var service: null
  property string mode: "bars"
  property real progress: 0
  property bool seekable: false

  signal seekRequested(real fraction)
  signal cycleModeRequested()

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  readonly property color dim: Qt.darker(foreground, 1.5)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property var bars: service && Array.isArray(service.meterBars) ? service.meterBars : []
  readonly property var peaks: service && Array.isArray(service.meterPeaks) ? service.meterPeaks : []

  // Frequency spectrum and stereo L/R meters always read left-to-right.
  LayoutMirroring.enabled: false
  LayoutMirroring.childrenInherit: true

  visible: mode !== "off"
  implicitHeight: mode === "off" ? 0 : Style.space(34)
  height: implicitHeight

  // Spectrum bars mode (explicit x positioning so bars never stack)
  Item {
    id: barsContainer
    anchors.fill: parent
    visible: root.mode === "bars"

    readonly property real gap: Style.space(3)
    readonly property real slotW: Math.max(2, (width - gap * 19) / 20)

    Repeater {
      model: 20

      Item {
        required property int index
        readonly property real level: index < root.bars.length ? Math.max(0, Math.min(1, Number(root.bars[index]) || 0)) : 0
        readonly property real peak: index < root.peaks.length ? Math.max(0, Math.min(1, Number(root.peaks[index]) || 0)) : 0
        readonly property bool played: (index + 0.5) / 20.0 <= root.progress

        x: Math.round(index * (barsContainer.slotW + barsContainer.gap))
        y: 0
        width: Math.max(2, Math.floor(barsContainer.slotW))
        height: barsContainer.height

        Rectangle {
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.bottom: parent.bottom
          height: Math.max(Style.space(2), parent.height * parent.level)
          radius: Math.min(2, Style.cornerRadius)
          color: parent.played ? Commons.Color.accent : Qt.alpha(root.foreground, 0.30)

          Behavior on height {
            NumberAnimation { duration: Style.duration(45); easing.type: Easing.OutCubic }
          }
        }

        Rectangle {
          anchors.left: parent.left
          anchors.right: parent.right
          height: Math.max(1.5, Style.space(2))
          y: Math.max(0, (1.0 - parent.peak) * (parent.height - height))
          radius: 1
          color: Commons.Color.accent
          opacity: parent.peak > 0.04 ? 0.9 : 0

          Behavior on y {
            NumberAnimation { duration: Style.duration(60); easing.type: Easing.OutCubic }
          }
        }
      }
    }

    MouseArea {
      anchors.fill: parent
      cursorShape: root.seekable ? Qt.PointingHandCursor : Qt.ArrowCursor
      acceptedButtons: Qt.LeftButton | Qt.RightButton
      onClicked: function(mouse) {
        if (mouse.button === Qt.RightButton) {
          root.cycleModeRequested()
        } else if (root.seekable && width > 0) {
          root.seekRequested(Math.max(0, Math.min(1, mouse.x / width)))
        }
      }
      onPositionChanged: function(mouse) {
        if (pressed && (mouse.buttons & Qt.LeftButton) && root.seekable && width > 0) {
          root.seekRequested(Math.max(0, Math.min(1, mouse.x / width)))
        }
      }
    }
  }

  // Stereo L/R segmented VU meter mode (static 2 rows, zero per-frame recreation)
  Item {
    id: vuContainer
    anchors.fill: parent
    visible: root.mode === "vu"

    readonly property real rowGap: Style.space(4)
    readonly property real rowH: Math.max(8, (height - rowGap) / 2)
    readonly property real labelW: Style.space(16)
    readonly property real segAreaW: Math.max(20, width - labelW)
    readonly property real segGap: Style.space(2)
    readonly property real segW: Math.max(2, (segAreaW - segGap * 19) / 20)

    Repeater {
      model: ["L", "R"]

      Item {
        required property string modelData
        required property int index

        readonly property bool isLeft: index === 0
        readonly property real chLevel: root.service ? (isLeft ? (Number(root.service.vuLeft) || 0) : (Number(root.service.vuRight) || 0)) : 0
        readonly property real chPeak: root.service ? (isLeft ? (Number(root.service.vuPeakLeft) || 0) : (Number(root.service.vuPeakRight) || 0)) : 0
        readonly property bool chClip: !!(root.service && (isLeft ? root.service.vuClipLeft : root.service.vuClipRight))

        x: 0
        y: Math.round(index * (vuContainer.rowH + vuContainer.rowGap))
        width: vuContainer.width
        height: vuContainer.rowH

        PlainText {
          x: 0
          width: vuContainer.labelW
          anchors.verticalCenter: parent.verticalCenter
          text: parent.modelData
          color: parent.chClip ? root.urgent : root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          font.bold: true
        }

        Repeater {
          model: 20

          Rectangle {
            required property int index
            readonly property bool lit: (index + 0.5) / 20.0 <= parent.chLevel
            readonly property bool isPeak: parent.chPeak > 0.04 && Math.min(19, Math.floor(parent.chPeak * 20)) === index

            x: Math.round(vuContainer.labelW + index * (vuContainer.segW + vuContainer.segGap))
            y: Style.space(2)
            width: Math.max(2, Math.floor(vuContainer.segW))
            height: Math.max(4, parent.height - Style.space(4))
            radius: Math.min(2, Style.cornerRadius)
            color: {
              if (!lit && !isPeak) return Qt.alpha(root.foreground, 0.10)
              if (index >= 18) return root.urgent
              if (index >= 14) return Commons.Color.accent
              return Qt.alpha(root.foreground, isPeak ? 0.95 : 0.78)
            }
          }
        }
      }
    }

    MouseArea {
      anchors.fill: parent
      cursorShape: Qt.PointingHandCursor
      acceptedButtons: Qt.LeftButton | Qt.RightButton
      onClicked: root.cycleModeRequested()
    }
  }
}

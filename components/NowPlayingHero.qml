import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "Sanitize.js" as Sanitize

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.4)
  readonly property color dimmer: Qt.darker(foreground, 1.7)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property bool hasTrack: !!(service && (service.trackTitle !== "" || service.trackUri !== ""))
  readonly property bool isPlaying: !!(service && service.isPlaying)
  readonly property int durationMs: service ? Math.max(0, Number(service.durationMs) || 0) : 0
  readonly property int positionMs: service ? Math.max(0, Number(service.positionMs) || 0) : 0
  readonly property int volume: service ? Math.max(0, Math.min(100, Number(service.volume) || 0)) : 0
  readonly property string repeatMode: service ? String(service.repeatMode || "off") : "off"

  spacing: Style.space(10)

  // Track artwork + metadata + active device badge
  Row {
    width: parent.width
    spacing: Style.space(12)

    BorderSurface {
      width: Style.space(64)
      height: Style.space(64)
      radius: Style.spacing.labelGap
      color: Style.normalFillFor(root.foreground, Commons.Color.accent)
      borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

      SizedImage {
        anchors.fill: parent
        anchors.margins: Style.space(2)
        crop: true
        url: root.service && root.service.trackArtUrl ? root.service.trackArtUrl : ""
        visible: url !== ""
      }

      PlainText {
        anchors.centerIn: parent
        visible: !root.service || !root.service.trackArtUrl
        text: "󰝚"
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.displayLarge
      }
    }

    Column {
      width: parent.width - Style.space(76)
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(3)

      PlainText {
        width: parent.width
        text: root.hasTrack ? root.service.trackTitle : (root.strings ? root.strings.t("player.nothingPlaying") : "Nothing playing")
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.subtitle
        font.bold: true
        elide: Text.ElideRight
      }

      PlainText {
        width: parent.width
        text: root.service && root.service.trackArtist ? root.service.trackArtist : ""
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.bodySmall
        elide: Text.ElideRight
        visible: text !== ""
      }

      PlainText {
        width: parent.width
        text: root.service && (root.service.trackAlbum || root.service.contextName)
          ? (root.service.trackAlbum || root.service.contextName)
          : ""
        color: root.dimmer
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
        visible: text !== ""
      }

      // Device status row
      Row {
        spacing: Style.space(6)
        visible: !!(root.service && root.service.deviceName !== "")

        PlainText {
          anchors.verticalCenter: parent.verticalCenter
          text: root.service ? ("󰓃 " + root.service.deviceName) : ""
          color: root.service && root.service.isActiveDevice ? Commons.Color.accent : root.dimmer
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
        }

        Button {
          visible: !!(root.service && !root.service.isActiveDevice)
          text: root.strings ? root.strings.t("player.activateDevice") : "Activate"
          foreground: root.foreground
          fontFamily: root.fontFamily
          fontSize: Style.font.caption
          bordered: true
          horizontalPadding: Style.space(6)
          verticalPadding: Style.space(2)
          onClicked: if (root.service) root.service.activate()
        }
      }
    }
  }

  // Timeline seek slider + elapsed/total timestamps
  Column {
    width: parent.width
    spacing: Style.space(2)
    visible: root.hasTrack

    PanelSlider {
      id: seekSlider
      width: parent.width
      bar: root.bar
      minimum: 0
      maximum: Math.max(1, root.durationMs)
      step: 5000
      value: root.positionMs
      fillColor: Commons.Color.accent
      onReleased: function(val) {
        if (root.service) root.service.seek(Math.round(val))
      }
    }

    Item {
      width: parent.width
      height: elapsedText.implicitHeight

      PlainText {
        id: elapsedText
        anchors.left: parent.left
        text: Sanitize.formatDuration(seekSlider.dragging ? seekSlider.liveValue : root.positionMs)
        color: root.dimmer
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }

      PlainText {
        anchors.right: parent.right
        text: Sanitize.formatDuration(root.durationMs)
        color: root.dimmer
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  // Transport controls (never mirrored in RTL, matching media glyphs)
  Row {
    anchors.horizontalCenter: parent.horizontalCenter
    spacing: Style.space(6)
    LayoutMirroring.enabled: false
    LayoutMirroring.childrenInherit: true

    Button {
      iconText: "󰒟"
      foreground: root.foreground
      selected: !!(root.service && root.service.shuffle)
      tooltipText: root.strings ? root.strings.t("player.shuffle") : "Shuffle"
      horizontalPadding: Style.spacing.controlPaddingX
      verticalPadding: Style.spacing.controlPaddingY
      onClicked: if (root.service) root.service.toggleShuffle()
    }

    Button {
      iconText: "󰒮"
      foreground: root.foreground
      tooltipText: root.strings ? root.strings.t("player.previous") : "Previous"
      horizontalPadding: Style.spacing.controlPaddingX
      verticalPadding: Style.spacing.controlPaddingY
      onClicked: if (root.service) root.service.prev()
    }

    Button {
      iconText: root.isPlaying ? "󰏤" : "󰐊"
      foreground: root.foreground
      bordered: true
      iconSize: Style.font.iconLarge
      tooltipText: root.strings ? root.strings.t(root.isPlaying ? "player.pause" : "player.play") : ""
      horizontalPadding: Style.spacing.panelGap
      verticalPadding: Style.spacing.controlPaddingY
      onClicked: if (root.service) root.service.playPause()
    }

    Button {
      iconText: "󰒭"
      foreground: root.foreground
      tooltipText: root.strings ? root.strings.t("player.next") : "Next"
      horizontalPadding: Style.spacing.controlPaddingX
      verticalPadding: Style.spacing.controlPaddingY
      onClicked: if (root.service) root.service.next()
    }

    Button {
      iconText: root.repeatMode === "track" ? "󰑘" : "󰑖"
      foreground: root.foreground
      selected: root.repeatMode !== "off"
      tooltipText: {
        if (!root.strings) return ""
        if (root.repeatMode === "track") return root.strings.t("player.repeatTrack")
        if (root.repeatMode === "context") return root.strings.t("player.repeatContext")
        return root.strings.t("player.repeatOff")
      }
      horizontalPadding: Style.spacing.controlPaddingX
      verticalPadding: Style.spacing.controlPaddingY
      onClicked: if (root.service) root.service.cycleRepeat()
    }
  }

  // Soloist volume row
  Row {
    width: parent.width
    spacing: Style.space(8)

    PlainText {
      anchors.verticalCenter: parent.verticalCenter
      text: root.volume === 0 ? "󰝟" : (root.volume < 45 ? "󰖀" : "󰕾")
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.body
      width: Style.space(18)
      horizontalAlignment: Text.AlignHCenter
    }

    PanelSlider {
      id: volSlider
      anchors.verticalCenter: parent.verticalCenter
      width: parent.width - Style.space(62)
      bar: root.bar
      minimum: 0
      maximum: 100
      integer: true
      step: 5
      value: root.volume
      onReleased: function(val) {
        if (root.service) root.service.setVolume(Math.round(val))
      }
    }

    PlainText {
      anchors.verticalCenter: parent.verticalCenter
      width: Style.space(28)
      horizontalAlignment: Text.AlignRight
      text: root.strings
        ? root.strings.t("player.volumePercent").arg(Commons.I18n.formatNumber(Math.round(volSlider.dragging ? volSlider.liveValue : root.volume), 0))
        : (Math.round(volSlider.dragging ? volSlider.liveValue : root.volume) + "%")
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}

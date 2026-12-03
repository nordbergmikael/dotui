import QtQuick
import QtQuick.Effects
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "Sanitize.js" as Sanitize

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null

  signal artistClicked(string artistName)
  signal settingsClicked()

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
  readonly property bool shuffleActive: !!(service && service.shuffle)
  readonly property bool repeatActive: repeatMode !== "off"
  readonly property bool trackSaved: !!(service && service.trackSaved)
  readonly property bool canLikeTrack: !!(hasTrack && service && service.webAuthenticated && String(service.trackUri || "").indexOf("spotify:track:") === 0)
  readonly property string vizMode: service ? String(service.visualizerMode || "bars") : "off"
  readonly property string artUrl: service && service.trackArtUrl ? String(service.trackArtUrl) : ""

  spacing: Style.space(10)

  // Track artwork + metadata + subtle ambient cover glow + PipeWire format pill
  Item {
    width: parent.width
    implicitHeight: heroRow.implicitHeight + Style.space(8)
    height: implicitHeight
    clip: true

    // Subtle blurred album-art atmosphere behind hero (0px extra height)
    Image {
      id: glowSource
      anchors.fill: parent
      visible: false
      asynchronous: true
      sourceSize: Qt.size(48, 48)
      fillMode: Image.PreserveAspectCrop
      source: root.service && root.service.ambientGlow ? root.artUrl : ""
    }

    MultiEffect {
      anchors.fill: parent
      source: glowSource
      visible: !!(root.service && root.service.ambientGlow && root.artUrl !== "" && !Style.reduceMotion)
      opacity: visible && glowSource.status === Image.Ready ? 0.16 : 0.0
      blurEnabled: true
      blur: 1.0
      blurMax: 48
      saturation: 0.35

      Behavior on opacity {
        NumberAnimation { duration: Style.duration(220); easing.type: Easing.OutCubic }
      }
    }

    Row {
      id: heroRow
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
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
          url: root.artUrl
          visible: url !== ""
          opacity: url !== "" ? 1.0 : 0.0

          Behavior on opacity {
            NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic }
          }
        }

        PlainText {
          anchors.centerIn: parent
          visible: root.artUrl === ""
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

        Row {
          id: titleRow
          width: parent.width
          spacing: Style.space(4)

          PlainText {
            width: Math.max(
              Style.space(40),
              parent.width
                - (likeBtn.visible ? likeBtn.implicitWidth + titleRow.spacing : 0)
                - (settingsBtn.implicitWidth + titleRow.spacing)
            )
            anchors.verticalCenter: parent.verticalCenter
            text: root.hasTrack ? root.service.trackTitle : (root.strings ? root.strings.t("player.nothingPlaying") : "Nothing playing")
            color: root.foreground
            font.family: root.fontFamily
            font.pixelSize: Style.font.subtitle
            font.bold: true
            elide: Text.ElideRight
          }

          Button {
            id: likeBtn
            visible: root.canLikeTrack
            anchors.verticalCenter: parent.verticalCenter
            iconText: root.trackSaved ? "󰋑" : "󰋕"
            foreground: root.trackSaved ? Commons.Color.accent : root.dim
            selected: root.trackSaved
            tooltipText: root.strings ? root.strings.t(root.trackSaved ? "player.unlike" : "player.like") : ""
            horizontalPadding: Style.space(4)
            verticalPadding: Style.space(2)
            onClicked: if (root.service) root.service.toggleTrackSaved()
          }

          Button {
            id: settingsBtn
            anchors.verticalCenter: parent.verticalCenter
            iconText: "󰒓"
            foreground: root.dim
            tooltipText: root.strings ? root.strings.t("settings.openTooltip") : "Settings"
            horizontalPadding: Style.space(4)
            verticalPadding: Style.space(2)
            onClicked: root.settingsClicked()
          }
        }

        PlainText {
          width: parent.width
          text: root.service && root.service.trackArtist ? root.service.trackArtist : ""
          color: artistMouse.containsMouse ? Commons.Color.accent : root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.underline: artistMouse.containsMouse
          elide: Text.ElideRight
          visible: text !== ""

          MouseArea {
            id: artistMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: {
              if (!root.service) return
              var name = String(root.service.trackPrimaryArtist || root.service.trackArtist || "").trim()
              if (name !== "") root.artistClicked(name)
            }
          }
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

        // Device status + PipeWire live format pill
        Row {
          id: statusRow
          width: parent.width
          spacing: Style.space(6)
          visible: !!(root.service && (root.service.deviceName !== "" || root.service.audioFormatLabel !== ""))

          PlainText {
            anchors.verticalCenter: parent.verticalCenter
            visible: !!(root.service && root.service.deviceName !== "")
            width: Math.min(
              implicitWidth,
              Math.max(
                Style.space(40),
                statusRow.width
                  - (fmtPill.visible ? fmtPill.implicitWidth + statusRow.spacing : 0)
                  - (activateBtn.visible ? activateBtn.implicitWidth + statusRow.spacing : 0)
              )
            )
            text: root.service ? ("󰓃 " + root.service.deviceName) : ""
            color: root.service && root.service.isActiveDevice ? Commons.Color.accent : root.dimmer
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            elide: Text.ElideRight
          }

          BorderSurface {
            id: fmtPill
            visible: !!(root.service && root.service.showAudioFormat && root.service.audioFormatLabel !== "")
            anchors.verticalCenter: parent.verticalCenter
            implicitWidth: fmtText.implicitWidth + Style.space(8)
            implicitHeight: fmtText.implicitHeight + Style.space(2)
            radius: Style.cornerRadius
            color: Style.normalFillFor(root.foreground, Commons.Color.accent)
            borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

            PlainText {
              id: fmtText
              anchors.centerIn: parent
              text: root.service ? String(root.service.audioFormatLabel || "") : ""
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Math.max(9, Style.font.caption - 1)
              font.bold: true
            }
          }

          Button {
            id: activateBtn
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
  }

  // Real-time PipeWire visualizer (Bars / Off) + seekbar
  Column {
    width: parent.width
    spacing: Style.space(3)
    visible: root.hasTrack

    AudioVisualizer {
      width: parent.width
      bar: root.bar
      service: root.service
      mode: root.vizMode
      seekable: root.durationMs > 0
      progress: root.durationMs > 0 ? Math.max(0, Math.min(1, (seekSlider.dragging ? seekSlider.liveValue : root.positionMs) / root.durationMs)) : 0
      onSeekRequested: function(fraction) {
        if (root.service && root.durationMs > 0) root.service.seek(Math.round(fraction * root.durationMs))
      }
      onCycleModeRequested: if (root.service) root.service.cycleVisualizerMode()
    }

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
      foreground: root.shuffleActive ? Commons.Color.accent : root.dim
      selected: root.shuffleActive
      bordered: root.shuffleActive
      tooltipText: root.strings ? root.strings.t(root.shuffleActive ? "player.shuffleOn" : "player.shuffleOff") : "Shuffle"
      horizontalPadding: Style.spacing.controlPaddingX
      verticalPadding: Style.spacing.controlPaddingY
      onClicked: if (root.service) root.service.toggleShuffle()

      Rectangle {
        visible: root.shuffleActive
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Style.space(2)
        width: 4
        height: 4
        radius: 2
        color: Commons.Color.accent
      }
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
      foreground: root.repeatActive ? Commons.Color.accent : root.dim
      selected: root.repeatActive
      bordered: root.repeatActive
      tooltipText: {
        if (!root.strings) return ""
        if (root.repeatMode === "track") return root.strings.t("player.repeatTrack")
        if (root.repeatMode === "context") return root.strings.t("player.repeatContext")
        return root.strings.t("player.repeatOff")
      }
      horizontalPadding: Style.spacing.controlPaddingX
      verticalPadding: Style.spacing.controlPaddingY
      onClicked: if (root.service) root.service.cycleRepeat()

      Rectangle {
        visible: root.repeatActive
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Style.space(2)
        width: 4
        height: 4
        radius: 2
        color: Commons.Color.accent
      }
    }
  }

  // Soloist volume row + 1-click visualizer toggle
  Row {
    id: volRow
    width: parent.width
    spacing: Style.space(6)

    Button {
      id: volIcon
      anchors.verticalCenter: parent.verticalCenter
      iconText: root.volume === 0 ? "󰝟" : (root.volume < 45 ? "󰖀" : "󰕾")
      foreground: root.volume === 0 ? (root.bar ? root.bar.urgent : Commons.Color.urgent) : root.dim
      tooltipText: root.strings ? root.strings.t(root.volume === 0 ? "player.unmute" : "player.mute") : ""
      horizontalPadding: Style.space(4)
      verticalPadding: Style.space(2)
      onClicked: if (root.service) root.service.toggleMute()
    }

    PanelSlider {
      id: volSlider
      anchors.verticalCenter: parent.verticalCenter
      width: Math.max(Style.space(60), volRow.width - volIcon.implicitWidth - volPct.width - vizBtn.width - volRow.spacing * 3)
      bar: root.bar
      minimum: 0
      maximum: 100
      integer: true
      step: root.service ? root.service.volumeStep : 5
      value: root.volume
      onReleased: function(val) {
        if (root.service) root.service.setVolume(Math.round(val))
      }
    }

    PlainText {
      id: volPct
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

    Button {
      id: vizBtn
      anchors.verticalCenter: parent.verticalCenter
      iconText: root.vizMode === "bars" ? "󰐰" : "󰐱"
      selected: root.vizMode === "bars"
      foreground: root.foreground
      tooltipText: {
        if (!root.strings) return ""
        var label = root.vizMode === "bars"
          ? root.strings.t("viz.modeBars")
          : root.strings.t("viz.modeOff")
        return Sanitize.plainText(root.strings.t("viz.toggleTooltip").arg(label))
      }
      horizontalPadding: Style.space(4)
      verticalPadding: Style.space(2)
      onClicked: if (root.service) root.service.cycleVisualizerMode()
    }
  }

  PlainText {
    width: parent.width
    visible: !!(root.service && root.service.lastError !== "")
    text: root.service ? String(root.service.lastError || "") : ""
    color: root.bar ? root.bar.urgent : Commons.Color.urgent
    font.family: root.fontFamily
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }
}

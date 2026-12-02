import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.4)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property bool connected: !!(service && service.connectionState === "connected")
  readonly property bool isExpired: !connected && !!(service && service.soloistExpired)
  readonly property string deviceLabel: service && service.deviceName
    ? service.deviceName
    : (strings ? strings.t("setup.defaultDevice") : "Soloist")

  spacing: Style.space(12)

  PanelHero {
    width: parent.width
    foreground: root.foreground
    fontFamily: root.fontFamily
    title: root.connected
      ? (root.strings ? root.strings.t("setup.awaitingTitle") : "Pair via Spotify Connect")
      : (root.isExpired
        ? (root.strings ? root.strings.t("setup.expiredTitle") : "Soloist build expired")
        : (root.strings ? root.strings.t("setup.disconnectedTitle") : "Soloist not running"))
    meta: root.connected
      ? (root.strings ? root.strings.t("setup.awaitingMeta") : "SOLOIST ONLINE")
      : (root.isExpired
        ? (root.strings ? root.strings.t("setup.expiredMeta") : "90-DAY BUILD LIMIT REACHED")
        : (root.strings ? root.strings.t("setup.disconnectedMeta") : "LOCAL WEBSOCKET OFFLINE"))

    iconComponent: Component {
      PlainText {
        text: "󰓇"
        color: root.connected ? Commons.Color.accent : (root.isExpired ? (root.bar ? root.bar.urgent : Commons.Color.urgent) : root.dim)
        font.family: root.fontFamily
        font.pixelSize: Style.font.display
      }
    }
  }

  PlainText {
    width: parent.width
    wrapMode: Text.WordWrap
    color: root.dim
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    text: root.connected
      ? (root.strings ? root.strings.t("setup.awaitingBody").arg(root.deviceLabel) : "")
      : (root.isExpired
        ? (root.strings && root.service ? root.strings.t("setup.expiredBody").arg(root.service.soloistExpiresDate) : "")
        : (root.strings ? root.strings.t("setup.disconnectedBody") : ""))
  }

  BorderSurface {
    visible: !root.connected && !root.isExpired
    width: parent.width
    implicitHeight: cmdCol.implicitHeight + Style.space(16)
    radius: Style.spacing.labelGap
    color: Style.normalFillFor(root.foreground, Commons.Color.accent)
    borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

    Column {
      id: cmdCol
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.margins: Style.space(8)
      spacing: Style.space(4)

      PlainText {
        text: root.strings ? root.strings.t("setup.commandLabel") : "Run locally"
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
      }

      PlainText {
        width: parent.width
        wrapMode: Text.WrapAnywhere
        text: "soloist --device-name \"Omarchy\" --ws 127.0.0.1:0"
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  PlainText {
    visible: !!(root.service && root.service.endpoint !== "")
    width: parent.width
    text: root.strings && root.service ? root.strings.t("setup.endpoint").arg(root.service.endpoint) : ""
    color: root.dim
    font.family: root.fontFamily
    font.pixelSize: Style.font.caption
    elide: Text.ElideRight
  }

  Row {
    anchors.right: parent.right
    spacing: Style.space(6)

    Button {
      visible: root.isExpired
      text: root.strings ? root.strings.t("setup.openDownloads") : "Open downloads ↗"
      bordered: true
      foreground: Commons.Color.accent
      fontFamily: root.fontFamily
      onClicked: if (root.service) root.service.openSoloistDownloads()
    }

    Button {
      text: root.strings ? root.strings.t("setup.retry") : "Retry connection"
      iconText: "󰑐"
      bordered: true
      foreground: root.foreground
      fontFamily: root.fontFamily
      onClicked: if (root.service) root.service.reconnect()
    }
  }
}

import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null

  property bool cmdCopied: false
  readonly property string localCommand: "soloist --device-name \"Omarchy\" --ws 127.0.0.1:0"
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

  Timer {
    id: cmdCopyTimer
    interval: 1500
    repeat: false
    onTriggered: root.cmdCopied = false
  }

  BorderSurface {
    visible: !root.connected && !root.isExpired
    width: parent.width
    implicitHeight: Math.max(cmdCol.implicitHeight, copyCmdBtn.implicitHeight) + Style.space(16)
    radius: Style.spacing.labelGap
    color: Style.normalFillFor(root.foreground, Commons.Color.accent)
    borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

    Column {
      id: cmdCol
      anchors.left: parent.left
      anchors.right: copyCmdBtn.left
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(8)
      anchors.rightMargin: Style.space(6)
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
        text: root.localCommand
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }
    }

    Button {
      id: copyCmdBtn
      anchors.right: parent.right
      anchors.rightMargin: Style.space(6)
      anchors.verticalCenter: parent.verticalCenter
      iconText: root.cmdCopied ? "󰄬" : "󰆏"
      foreground: root.cmdCopied ? Commons.Color.accent : root.dim
      tooltipText: root.strings ? root.strings.t(root.cmdCopied ? "common.copied" : "common.copy") : ""
      horizontalPadding: Style.space(4)
      verticalPadding: Style.space(2)
      onClicked: {
        if (root.service) root.service.copyText(root.localCommand)
        root.cmdCopied = true
        cmdCopyTimer.restart()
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

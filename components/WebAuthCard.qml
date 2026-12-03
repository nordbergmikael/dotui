import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null

  signal focusPanelRequested()

  property bool uriCopied: false
  readonly property bool inputFocused: clientIdInput.activeFocus
  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.4)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  function clearInputFocus() {
    clientIdInput.focus = false
  }

  function syncClientIdFromService() {
    if (!root.service || clientIdInput.activeFocus) return
    var next = String(root.service.webClientId || "")
    if (next !== "" && clientIdInput.text !== next) clientIdInput.text = next
  }

  Component.onCompleted: syncClientIdFromService()

  Connections {
    target: root.service
    function onWebClientIdChanged() { root.syncClientIdFromService() }
  }

  spacing: Style.space(10)

  PlainText {
    width: parent.width
    text: root.strings ? root.strings.t("web.title") : "Connect Spotify Web API"
    color: root.foreground
    font.family: root.fontFamily
    font.pixelSize: Style.font.subtitle
    font.bold: true
  }

  PlainText {
    width: parent.width
    wrapMode: Text.WordWrap
    text: root.strings ? root.strings.t("web.body") : ""
    color: root.dim
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
  }

  Timer {
    id: uriCopyTimer
    interval: 1500
    repeat: false
    onTriggered: root.uriCopied = false
  }

  BorderSurface {
    width: parent.width
    implicitHeight: Math.max(uriCol.implicitHeight, copyUriBtn.implicitHeight) + Style.space(12)
    radius: Style.spacing.labelGap
    color: Style.normalFillFor(root.foreground, Commons.Color.accent)
    borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

    Column {
      id: uriCol
      anchors.left: parent.left
      anchors.right: copyUriBtn.left
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(6)
      anchors.rightMargin: Style.space(6)
      spacing: Style.space(2)

      PlainText {
        text: root.strings ? root.strings.t("web.redirectUriLabel") : "Redirect URI"
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
      }

      PlainText {
        width: parent.width
        wrapMode: Text.WrapAnywhere
        text: root.service && root.service.webRedirectUri ? String(root.service.webRedirectUri) : "http://127.0.0.1:8888/callback"
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }
    }

    Button {
      id: copyUriBtn
      anchors.right: parent.right
      anchors.rightMargin: Style.space(6)
      anchors.verticalCenter: parent.verticalCenter
      iconText: root.uriCopied ? "󰄬" : "󰆏"
      foreground: root.uriCopied ? Commons.Color.accent : root.dim
      tooltipText: root.strings ? root.strings.t(root.uriCopied ? "common.copied" : "common.copy") : ""
      horizontalPadding: Style.space(4)
      verticalPadding: Style.space(2)
      onClicked: {
        var uri = root.service && root.service.webRedirectUri ? String(root.service.webRedirectUri) : "http://127.0.0.1:8888/callback"
        if (root.service) root.service.copyText(uri)
        root.uriCopied = true
        uriCopyTimer.restart()
      }
    }
  }

  Row {
    width: parent.width
    spacing: Style.space(6)

    TextField {
      id: clientIdInput
      width: parent.width - saveBtn.implicitWidth - Style.space(6)
      foreground: root.foreground
      accent: Commons.Color.accent
      font.family: root.fontFamily
      placeholderText: root.strings ? root.strings.t("web.clientIdPlaceholder") : "Spotify Client ID"
      onAccepted: {
        if (root.service) root.service.saveClientId(text)
        focus = false
        root.focusPanelRequested()
      }
      Keys.onEscapePressed: {
        focus = false
        root.focusPanelRequested()
      }
    }

    Button {
      id: saveBtn
      anchors.verticalCenter: clientIdInput.verticalCenter
      text: root.strings ? root.strings.t("web.saveClientId") : "Save"
      bordered: true
      foreground: root.foreground
      fontFamily: root.fontFamily
      onClicked: {
        if (root.service) root.service.saveClientId(clientIdInput.text)
        clientIdInput.focus = false
        root.focusPanelRequested()
      }
    }
  }

  PlainText {
    width: parent.width
    visible: !!(root.service && root.service.webAuthError && String(root.service.webAuthError) !== "")
    wrapMode: Text.WordWrap
    text: root.service ? String(root.service.webAuthError || "") : ""
    color: bar ? bar.urgent : Commons.Color.urgent
    font.family: root.fontFamily
    font.pixelSize: Style.font.caption
  }

  Row {
    anchors.right: parent.right
    spacing: Style.space(6)

    Button {
      visible: !!(root.service && root.service.webAuthorizing)
      text: root.strings ? root.strings.t("web.cancel") : "Cancel"
      foreground: root.foreground
      fontFamily: root.fontFamily
      onClicked: if (root.service) root.service.cancelWebLogin()
    }

    Button {
      text: root.service && root.service.webAuthorizing
        ? (root.strings ? root.strings.t("web.authorizing") : "Waiting...")
        : (root.strings ? root.strings.t("web.signIn") : "Sign in with Spotify")
      iconText: "󰓇"
      bordered: true
      enabled: !!(root.service && !root.service.webAuthorizing && (root.service.webHasClientId || clientIdInput.text.trim().length >= 16))
      opacity: enabled ? 1.0 : 0.45
      foreground: root.foreground
      fontFamily: root.fontFamily
      onClicked: {
        if (!root.service) return
        clientIdInput.focus = false
        root.focusPanelRequested()
        root.service.startWebLogin(clientIdInput.text)
      }
    }
  }
}

import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null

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

  BorderSurface {
    width: parent.width
    implicitHeight: uriCol.implicitHeight + Style.space(12)
    radius: Style.spacing.labelGap
    color: Style.normalFillFor(root.foreground, Commons.Color.accent)
    borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

    Column {
      id: uriCol
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.margins: Style.space(6)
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
      }
      Keys.onEscapePressed: focus = false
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
        var typed = clientIdInput.text.trim()
        if (typed !== "" && typed !== String(root.service.webClientId || "")) {
          root.service.saveClientId(typed)
        }
        clientIdInput.focus = false
        root.service.startWebLogin()
      }
    }
  }
}

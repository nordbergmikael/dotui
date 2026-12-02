import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null

  signal closeRequested()
  signal helpRequested()

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  spacing: Style.space(10)

  // Header bar: Back + Settings title + Help (?)
  Item {
    width: parent.width
    height: Math.max(backBtn.implicitHeight, helpBtn.implicitHeight)

    Button {
      id: backBtn
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      iconText: "󰁍"
      tooltipText: root.strings ? root.strings.t("browse.back") : "Back"
      foreground: root.foreground
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(3)
      onClicked: root.closeRequested()
    }

    PlainText {
      anchors.left: backBtn.right
      anchors.right: helpBtn.left
      anchors.leftMargin: Style.space(8)
      anchors.rightMargin: Style.space(8)
      anchors.verticalCenter: parent.verticalCenter
      text: root.strings ? root.strings.t("settings.title") : "Settings"
      color: root.foreground
      font.family: root.fontFamily
      font.pixelSize: Style.font.subtitle
      font.bold: true
      elide: Text.ElideRight
    }

    Button {
      id: helpBtn
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      iconText: "󰋗"
      tooltipText: root.strings ? root.strings.t("help.title") : "Keyboard shortcuts"
      foreground: root.dim
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(3)
      onClicked: root.helpRequested()
    }
  }

  Flickable {
    width: parent.width
    height: Math.min(contentHeight, Style.space(460))
    contentWidth: width
    contentHeight: settingsCol.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    Column {
      id: settingsCol
      width: parent.width
      spacing: Style.space(8)

      PanelSectionHeader {
        foreground: root.foreground
        fontFamily: root.fontFamily
        text: root.strings ? root.strings.t("settings.visualSection") : "Visual & Bar"
      }

      Toggle {
        width: parent.width
        implicitHeight: Style.space(44)
        foreground: root.foreground
        accent: Commons.Color.accent
        fontFamily: root.fontFamily
        titleSize: Style.font.bodySmall
        label: root.strings ? root.strings.t("settings.spectrumLabel") : "Spectrum bars"
        description: root.strings ? root.strings.t("settings.spectrumDesc") : "Real-time 20-band spectrum in panel"
        checked: !!(root.service && root.service.visualizerMode === "bars")
        onClicked: if (root.service) root.service.setPref("visualizerMode", checked ? "off" : "bars")
      }

      Toggle {
        width: parent.width
        implicitHeight: Style.space(44)
        foreground: root.foreground
        accent: Commons.Color.accent
        fontFamily: root.fontFamily
        titleSize: Style.font.bodySmall
        label: root.strings ? root.strings.t("settings.barEqLabel") : "Bar mini-EQ"
        description: root.strings ? root.strings.t("settings.barEqDesc") : "Live 4-bar equalizer in top bar while playing"
        checked: !!(root.service && root.service.barVisualizer)
        onClicked: if (root.service) root.service.setPref("barVisualizer", !checked)
      }

      Toggle {
        width: parent.width
        implicitHeight: Style.space(44)
        foreground: root.foreground
        accent: Commons.Color.accent
        fontFamily: root.fontFamily
        titleSize: Style.font.bodySmall
        label: root.strings ? root.strings.t("settings.peekLabel") : "Bar track peek"
        description: root.strings ? root.strings.t("settings.peekDesc") : "Briefly show track & artist on song change"
        checked: !!(root.service && root.service.barTrackPeek)
        onClicked: if (root.service) root.service.setPref("barTrackPeek", !checked)
      }

      Toggle {
        width: parent.width
        implicitHeight: Style.space(44)
        foreground: root.foreground
        accent: Commons.Color.accent
        fontFamily: root.fontFamily
        titleSize: Style.font.bodySmall
        label: root.strings ? root.strings.t("settings.glowLabel") : "Ambient cover glow"
        description: root.strings ? root.strings.t("settings.glowDesc") : "Subtle blurred album-art glow behind Now Playing"
        checked: !!(root.service && root.service.ambientGlow)
        onClicked: if (root.service) root.service.setPref("ambientGlow", !checked)
      }

      Toggle {
        width: parent.width
        implicitHeight: Style.space(44)
        foreground: root.foreground
        accent: Commons.Color.accent
        fontFamily: root.fontFamily
        titleSize: Style.font.bodySmall
        label: root.strings ? root.strings.t("settings.formatLabel") : "PipeWire audio format"
        description: root.strings ? root.strings.t("settings.formatDesc") : "Show live sample rate & format beside device"
        checked: !!(root.service && root.service.showAudioFormat)
        onClicked: if (root.service) root.service.setPref("showAudioFormat", !checked)
      }

      PanelSectionHeader {
        foreground: root.foreground
        fontFamily: root.fontFamily
        text: root.strings ? root.strings.t("settings.controlsSection") : "Controls"
      }

      BorderSurface {
        width: parent.width
        implicitHeight: volStepCol.implicitHeight + Style.space(16)
        radius: Style.cornerRadius
        color: Style.normalFillFor(root.foreground, Commons.Color.accent)
        borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

        Column {
          id: volStepCol
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.margins: Style.space(8)
          spacing: Style.space(6)

          Item {
            width: parent.width
            height: volStepLabel.implicitHeight

            PlainText {
              id: volStepLabel
              anchors.left: parent.left
              text: root.strings ? root.strings.t("settings.volumeStepLabel") : "Scroll volume step"
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
              font.bold: true
            }

            PlainText {
              anchors.right: parent.right
              text: root.strings
                ? root.strings.t("player.volumePercent").arg(Commons.I18n.formatNumber(Math.round(volStepSlider.dragging ? volStepSlider.liveValue : (root.service ? root.service.volumeStep : 5)), 0))
                : (Math.round(volStepSlider.dragging ? volStepSlider.liveValue : (root.service ? root.service.volumeStep : 5)) + "%")
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          PanelSlider {
            id: volStepSlider
            width: parent.width
            bar: root.bar
            minimum: 1
            maximum: 20
            integer: true
            step: 1
            value: root.service ? root.service.volumeStep : 5
            onReleased: function(val) {
              if (root.service) root.service.setPref("volumeStep", Math.round(val))
            }
          }
        }
      }

      Toggle {
        width: parent.width
        implicitHeight: Style.space(44)
        foreground: root.foreground
        accent: Commons.Color.accent
        fontFamily: root.fontFamily
        titleSize: Style.font.bodySmall
        label: root.strings ? root.strings.t("settings.pauseOnLockLabel") : "Pause on screen lock"
        description: root.strings ? root.strings.t("settings.pauseOnLockDesc") : "Automatically pause playback when the screen locks"
        checked: !!(root.service && root.service.pauseOnLock)
        onClicked: if (root.service) root.service.setPref("pauseOnLock", !checked)
      }

      PanelSectionHeader {
        foreground: root.foreground
        fontFamily: root.fontFamily
        text: root.strings ? root.strings.t("settings.connectionsSection") : "Connections"
      }

      // Soloist status card
      BorderSurface {
        width: parent.width
        implicitHeight: soloistRow.implicitHeight + Style.space(16)
        radius: Style.cornerRadius
        color: Style.normalFillFor(root.foreground, Commons.Color.accent)
        borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

        Item {
          id: soloistRow
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.margins: Style.space(8)
          implicitHeight: Math.max(soloistInfo.implicitHeight, reconnectBtn.implicitHeight)

          Column {
            id: soloistInfo
            anchors.left: parent.left
            anchors.right: reconnectBtn.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(2)

            PlainText {
              width: parent.width
              text: root.strings ? root.strings.t("settings.soloistTitle") : "Spotify Soloist"
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
              font.bold: true
            }

            PlainText {
              width: parent.width
              elide: Text.ElideRight
              text: {
                if (!root.service) return ""
                var st = root.service.connectionState === "connected"
                  ? (root.strings ? root.strings.t("settings.connected") : "Connected")
                  : (root.strings ? root.strings.t("settings.disconnected") : "Disconnected")
                var ep = root.service.endpoint ? (" · " + root.service.endpoint) : ""
                return st + ep
              }
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }

            PlainText {
              width: parent.width
              visible: !!(root.service && root.service.soloistVersion !== "")
              elide: Text.ElideRight
              text: {
                if (!root.service || root.service.soloistVersion === "") return ""
                if (root.service.soloistExpired) {
                  return root.strings
                    ? root.strings.t("settings.soloistExpiredLine").arg(root.service.soloistVersion).arg(root.service.soloistExpiresDate)
                    : ("v" + root.service.soloistVersion + " · Expired (" + root.service.soloistExpiresDate + ")")
                }
                return root.strings
                  ? root.strings.t("settings.soloistDaysLine").arg(root.service.soloistVersion).arg(Commons.I18n.formatNumber(root.service.soloistDaysRemaining, 0)).arg(root.service.soloistExpiresDate)
                  : ("v" + root.service.soloistVersion + " · " + root.service.soloistDaysRemaining + "d left (" + root.service.soloistExpiresDate + ")")
              }
              color: root.service && root.service.soloistExpired
                ? (root.bar ? root.bar.urgent : Commons.Color.urgent)
                : (root.service && root.service.soloistExpiringSoon ? Commons.Color.accent : root.dim)
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          Row {
            id: reconnectBtn
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(6)

            Button {
              text: root.strings ? root.strings.t("settings.soloistDownloads") : "Update ↗"
              bordered: true
              foreground: root.service && (root.service.soloistExpired || root.service.soloistExpiringSoon)
                ? Commons.Color.accent
                : root.foreground
              fontFamily: root.fontFamily
              fontSize: Style.font.caption
              horizontalPadding: Style.space(8)
              verticalPadding: Style.space(3)
              onClicked: if (root.service) root.service.openSoloistDownloads()
            }

            Button {
              text: root.strings ? root.strings.t("settings.reconnect") : "Reconnect"
              bordered: true
              foreground: root.foreground
              fontFamily: root.fontFamily
              fontSize: Style.font.caption
              horizontalPadding: Style.space(8)
              verticalPadding: Style.space(3)
              onClicked: if (root.service) root.service.reconnect()
            }
          }
        }
      }

      // Spotify Web API status card
      BorderSurface {
        width: parent.width
        implicitHeight: webCol.implicitHeight + Style.space(16)
        radius: Style.cornerRadius
        color: Style.normalFillFor(root.foreground, Commons.Color.accent)
        borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

        Column {
          id: webCol
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.margins: Style.space(8)
          spacing: Style.space(6)

          Item {
            width: parent.width
            implicitHeight: Math.max(webInfo.implicitHeight, webActionRow.implicitHeight)

            Column {
              id: webInfo
              anchors.left: parent.left
              anchors.right: webActionRow.left
              anchors.rightMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(2)

              PlainText {
                width: parent.width
                text: root.strings ? root.strings.t("settings.webApiTitle") : "Spotify Web API"
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
                font.bold: true
              }

              PlainText {
                width: parent.width
                elide: Text.ElideRight
                text: root.service && root.service.webAuthenticated
                  ? (root.strings ? root.strings.t("settings.signedIn") : "Signed in")
                  : (root.strings ? root.strings.t("settings.signedOut") : "Not signed in")
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }
            }

            Row {
              id: webActionRow
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(6)

              Button {
                visible: !!(root.service && root.service.webAuthenticated && !root.service.webHasLibraryModify)
                text: root.strings ? root.strings.t("settings.reauthorize") : "Re-authorize"
                bordered: true
                foreground: Commons.Color.accent
                fontFamily: root.fontFamily
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(3)
                onClicked: {
                  if (!root.service) return
                  root.service.logoutWeb()
                  root.service.startWebLogin()
                }
              }

              Button {
                visible: !!(root.service && root.service.webAuthenticated)
                text: root.strings ? root.strings.t("settings.signOutShort") : "Sign out"
                bordered: true
                foreground: root.foreground
                fontFamily: root.fontFamily
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(3)
                onClicked: if (root.service) root.service.logoutWeb()
              }

              Button {
                visible: !!(root.service && !root.service.webAuthenticated && root.service.webHasClientId)
                text: root.strings ? root.strings.t("web.signIn") : "Sign in"
                bordered: true
                foreground: root.foreground
                fontFamily: root.fontFamily
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(3)
                onClicked: if (root.service) root.service.startWebLogin()
              }
            }
          }

          PlainText {
            width: parent.width
            visible: !!(root.service && root.service.webAuthenticated && !root.service.webHasLibraryModify)
            wrapMode: Text.WordWrap
            text: root.strings ? root.strings.t("settings.reauthHint") : "Re-authorize once to enable saving tracks with the heart button."
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
      }
    }
  }
}

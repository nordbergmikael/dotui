import QtQuick
import Quickshell
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "components" as Components
import "components/Sanitize.js" as Sanitize

Panel {
  id: root
  moduleName: "io.github.nordbergmikael.dotui"
  ipcTarget: "io.github.nordbergmikael.dotui"
  manageIpc: false

  readonly property var svc: bar && bar.shell ? bar.shell.serviceFor("io.github.nordbergmikael.dotui") : null
  readonly property bool vertical: !!(bar && bar.vertical)
  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property int volumeStep: svc ? svc.volumeStep : Math.max(1, Math.min(20, Number(setting("volumeStep", 5)) || 5))

  readonly property bool isConnected: !!(svc && svc.connectionState === "connected")
  readonly property bool isLoggedIn: !!(svc && svc.loggedIn)
  readonly property bool isPlaying: !!(svc && svc.isPlaying)
  readonly property bool isReady: isConnected && isLoggedIn

  property bool peekVisible: false
  property string peekLabel: ""

  TextMetrics {
    id: peekMetrics
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    text: root.peekLabel
  }

  readonly property real peekTargetWidth: (!root.vertical && root.peekVisible && root.peekLabel !== "")
    ? Math.min(Style.space(240), Math.ceil(peekMetrics.advanceWidth) + Style.space(14))
    : 0

  implicitWidth: barButton.implicitWidth + peekTargetWidth
  implicitHeight: barButton.implicitHeight

  Behavior on implicitWidth {
    NumberAnimation { duration: Style.duration(220); easing.type: Easing.OutCubic }
  }

  Timer {
    id: peekTimer
    interval: 4500
    repeat: false
    onTriggered: root.peekVisible = false
  }

  Connections {
    target: root.svc
    function onTrackChanged(uri, title, artist) {
      if (!root.svc || !root.svc.barTrackPeek || root.opened || root.vertical) return
      var label = artist !== "" ? (title + " — " + artist) : title
      root.peekLabel = Sanitize.clipText(label, 80)
      root.peekVisible = true
      peekTimer.restart()
    }
    function onIsPlayingChanged() {
      if (!root.svc || root.svc.playbackStatus === "paused" || root.svc.playbackStatus === "idle") {
        root.peekVisible = false
        peekTimer.stop()
      }
    }
  }

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  function syncSettings() {
    if (svc && typeof svc.configure === "function") {
      svc.configure(root.settings || ({}))
    }
    if (svc && typeof svc.setReduceMotion === "function") {
      svc.setReduceMotion(Style.reduceMotion)
    }
  }

  onSvcChanged: syncSettings()
  onSettingsChanged: syncSettings()

  Connections {
    target: Style
    function onReduceMotionChanged() {
      if (root.svc && typeof root.svc.setReduceMotion === "function") {
        root.svc.setReduceMotion(Style.reduceMotion)
      }
    }
  }

  onOpenedChanged: {
    if (svc && typeof svc.registerPanelOpen === "function") {
      svc.registerPanelOpen(root.opened)
    }
    if (root.opened) {
      peekVisible = false
      peekTimer.stop()
      if (svc && isReady) svc.refreshQueue()
      Qt.callLater(function() {
        if (panel.loadedContent && panel.loadedContent.browseView) {
          panel.loadedContent.browseView.ensureTabLoaded()
        }
        if (panel.loadedContent && panel.loadedContent.keyCatcher) {
          panel.loadedContent.keyCatcher.forceActiveFocus()
        }
      })
    }
  }

  Component.onDestruction: {
    if (root.opened && svc && typeof svc.registerPanelOpen === "function") {
      svc.registerPanelOpen(false)
    }
  }

  readonly property string barTooltip: {
    if (!svc || svc.connectionState === "disconnected") {
      if (svc && svc.soloistExpired) return Sanitize.plainText(strings.t("tooltip.soloistExpired"))
      return Sanitize.plainText(strings.t("tooltip.disconnected"))
    }
    if (svc.connectionState === "connecting") return Sanitize.plainText(strings.t("tooltip.connecting"))
    if (!svc.loggedIn) return Sanitize.plainText(strings.t("tooltip.awaitingConnect"))
    if (svc.trackTitle !== "") {
      var artist = svc.trackArtist !== "" ? svc.trackArtist : strings.t("player.unknownArtist")
      return Sanitize.plainText(strings.t("tooltip.nowPlaying").arg(svc.trackTitle).arg(artist))
    }
    return Sanitize.plainText(strings.t("tooltip.ready"))
  }

  ShellIpc {
    enabled: true
    target: root.ipcTarget

    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.toggle() }
    function playPause(): void { if (root.svc) root.svc.playPause() }
    function next(): void { if (root.svc) root.svc.next() }
    function prev(): void { if (root.svc) root.svc.prev() }
  }

  Component {
    id: miniEqComponent
    Item {
      readonly property int canvasSize: root.vertical && root.bar && root.bar.barSize > 0
        ? Math.min(Style.bar.iconCanvas, Math.max(16, root.bar.barSize - 4))
        : Style.bar.iconCanvas
      width: canvasSize
      height: canvasSize

      Item {
        anchors.centerIn: parent
        width: 14
        height: Style.bar.iconSize

        Repeater {
          model: 4
          Item {
            required property int index
            readonly property var mini: root.svc && Array.isArray(root.svc.meterMini) ? root.svc.meterMini : []
            readonly property real lvl: index < mini.length ? Math.max(0.15, Math.min(1.0, Number(mini[index]) || 0.15)) : 0.15
            x: index * 4
            y: 0
            width: 2
            height: parent.height

            Rectangle {
              anchors.bottom: parent.bottom
              width: parent.width
              height: Math.max(2, Math.round(parent.height * parent.lvl))
              radius: 1
              color: Commons.Color.accent

              Behavior on height {
                NumberAnimation { duration: Style.duration(70); easing.type: Easing.OutCubic }
              }
            }
          }
        }
      }
    }
  }

  BarIconButton {
    id: barButton
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    bar: root.bar
    text: "󰓇"
    iconComponent: (root.isPlaying && root.svc && root.svc.barVisualizer && !Style.reduceMotion) ? miniEqComponent : null
    active: root.isPlaying
    activeColor: Commons.Color.accent
    dimmed: !root.isReady
    tooltipText: root.barTooltip

    onPressed: function(button) {
      if (button === Qt.LeftButton) {
        root.toggle()
      } else if (button === Qt.RightButton) {
        if (root.svc && root.isReady) root.svc.playPause()
      } else if (button === Qt.MiddleButton) {
        if (root.svc && root.isReady) root.svc.next()
      }
    }

    onWheelMoved: function(delta) {
      if (!root.svc || !root.isReady) return
      root.svc.adjustVolume((delta > 0 ? 1 : -1) * root.volumeStep)
    }
  }

  Item {
    id: peekBox
    anchors.left: barButton.right
    anchors.right: parent.right
    anchors.top: parent.top
    anchors.bottom: parent.bottom
    clip: true
    visible: !root.vertical && (root.width - barButton.implicitWidth) > 1

    Components.PlainText {
      id: peekText
      anchors.verticalCenter: parent.verticalCenter
      anchors.left: parent.left
      anchors.leftMargin: Style.space(4)
      anchors.right: parent.right
      anchors.rightMargin: Style.space(6)
      text: root.peekLabel
      color: root.barForeground
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      elide: Text.ElideRight
    }

    MouseArea {
      anchors.fill: parent
      cursorShape: Qt.PointingHandCursor
      onClicked: root.toggle()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: barButton
    bar: root.bar
    owner: root
    open: root.opened
    popoutSwitching: root.popoutSwitching
    popoutSwitchClosing: root.popoutSwitchClosing
    contentWidth: panel.fittedContentWidth(Style.space(420))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight, Style.space(620))
    focusTarget: panel.loadedContent ? panel.loadedContent.keyCatcher : null

    content: Component {
      Item {
        id: panelRoot
        property alias keyCatcher: catcher
        property alias browseView: browse
        property bool _returnConsumed: false
        property bool showHelp: false
        property bool showSettings: false
        property bool expiryBannerDismissed: false
        width: parent ? parent.width : Style.space(420)
        implicitHeight: bodyCol.implicitHeight

        PanelKeyCatcher {
          id: catcher
          anchors.fill: parent
          blocked: browse.inputFocused

          onCloseRequested: {
            if (panelRoot.showHelp) {
              panelRoot.showHelp = false
              Qt.callLater(function() { catcher.forceActiveFocus() })
              return
            }
            if (panelRoot.showSettings) {
              panelRoot.showSettings = false
              Qt.callLater(function() { catcher.forceActiveFocus() })
              return
            }
            if (browse.stepBack()) {
              Qt.callLater(function() { catcher.forceActiveFocus() })
              return
            }
            root.close()
          }

          onTabRequested: function(direction) {
            if (root.isReady && !panelRoot.showHelp) browse.cycleTab(direction)
          }

          onMoveRequested: function(dx, dy) {
            if (!root.isReady || panelRoot.showHelp) return
            if (dy !== 0) browse.moveCursor(dy)
            else if (dx !== 0) browse.handleHorizontal(dx)
          }

          onReturnRequested: {
            panelRoot._returnConsumed = true
            if (root.isReady && !panelRoot.showHelp) {
              if (!browse.activateCursor() && root.svc) root.svc.playPause()
            }
            Qt.callLater(function() { panelRoot._returnConsumed = false })
          }

          onActivateRequested: {
            if (panelRoot._returnConsumed) return
            if (root.isReady && root.svc) root.svc.playPause()
          }

          onTextKey: function(ch, modifiers) {
            if (ch === "?") {
              panelRoot.showSettings = false
              panelRoot.showHelp = !panelRoot.showHelp
              return
            }
            if (!root.isReady || !root.svc || panelRoot.showHelp || panelRoot.showSettings) return
            if (ch === "/") browse.focusSearch()
            else if (ch === "q") browse.queueCursorItem()
            else if (ch === "n") root.svc.next()
            else if (ch === "p") root.svc.prev()
            else if (ch === "s") root.svc.toggleShuffle()
            else if (ch === "r") root.svc.cycleRepeat()
            else if (ch === "f") root.svc.toggleTrackSaved()
            else if (ch === "v") root.svc.cycleVisualizerMode()
            else if (ch === "a" && !root.svc.isActiveDevice) root.svc.activate()
            else if (ch === "+" || ch === "=") root.svc.adjustVolume(root.volumeStep)
            else if (ch === "-") root.svc.adjustVolume(-root.volumeStep)
          }

          Column {
            id: bodyCol
            width: parent.width
            spacing: Style.space(12)

            BorderSurface {
              visible: panelRoot.showHelp
              width: parent.width
              implicitHeight: helpCol.implicitHeight + Style.space(16)
              radius: Style.spacing.labelGap
              color: Style.normalFillFor(root.foreground, Commons.Color.accent)
              borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

              Column {
                id: helpCol
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.margins: Style.space(8)
                spacing: Style.space(4)

                Components.PlainText {
                  text: strings.t("help.title")
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.bodySmall
                  font.bold: true
                }
                Components.PlainText { text: strings.t("help.playPause"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.navigate"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.select"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.tabs"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.search"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.skip"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.shuffleRepeat"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.like"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.visualizer"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
                Components.PlainText { text: strings.t("help.volume"); color: root.dim; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
              }
            }

            BorderSurface {
              visible: root.isReady && !panelRoot.showHelp && !panelRoot.showSettings && !!(root.svc && (root.svc.soloistExpired || (root.svc.soloistExpiringSoon && !panelRoot.expiryBannerDismissed)))
              width: parent.width
              implicitHeight: expiryBannerRow.implicitHeight + Style.space(12)
              radius: Style.spacing.labelGap
              color: Style.normalFillFor(root.foreground, Commons.Color.accent)
              borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

              Item {
                id: expiryBannerRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.margins: Style.space(6)
                implicitHeight: Math.max(expiryMsg.implicitHeight, expiryActions.implicitHeight)

                Components.PlainText {
                  id: expiryMsg
                  anchors.left: parent.left
                  anchors.right: expiryActions.left
                  anchors.rightMargin: Style.space(6)
                  anchors.verticalCenter: parent.verticalCenter
                  wrapMode: Text.WordWrap
                  text: {
                    if (!root.svc) return ""
                    if (root.svc.soloistExpired) return strings.t("soloist.expiredBanner")
                    var d = Math.max(0, Number(root.svc.soloistDaysRemaining) || 0)
                    return strings.tn("soloist.expiringBanner", d).arg(Commons.I18n.formatNumber(d, 0))
                  }
                  color: root.svc && root.svc.soloistExpired ? (root.bar ? root.bar.urgent : Commons.Color.urgent) : Commons.Color.accent
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                }

                Row {
                  id: expiryActions
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  spacing: Style.space(4)

                  Button {
                    text: strings.t("soloist.updateButton")
                    bordered: true
                    foreground: root.foreground
                    fontFamily: root.fontFamily
                    fontSize: Style.font.caption
                    horizontalPadding: Style.space(6)
                    verticalPadding: Style.space(2)
                    onClicked: if (root.svc) root.svc.openSoloistDownloads()
                  }

                  Button {
                    visible: !(root.svc && root.svc.soloistExpired)
                    iconText: "󰅖"
                    foreground: root.dim
                    horizontalPadding: Style.space(4)
                    verticalPadding: Style.space(2)
                    onClicked: panelRoot.expiryBannerDismissed = true
                  }
                }
              }
            }

            Components.SettingsView {
              width: parent.width
              visible: panelRoot.showSettings && !panelRoot.showHelp
              bar: root.bar
              service: root.svc
              strings: strings
              onCloseRequested: {
                panelRoot.showSettings = false
                Qt.callLater(function() { catcher.forceActiveFocus() })
              }
              onHelpRequested: {
                panelRoot.showSettings = false
                panelRoot.showHelp = true
              }
            }

            Components.SetupView {
              width: parent.width
              visible: !root.isReady && !panelRoot.showHelp && !panelRoot.showSettings
              bar: root.bar
              service: root.svc
              strings: strings
            }

            Components.NowPlayingHero {
              width: parent.width
              visible: root.isReady && !panelRoot.showHelp && !panelRoot.showSettings
              bar: root.bar
              service: root.svc
              strings: strings
              onArtistClicked: function(artistName) { browse.searchArtist(artistName) }
              onSettingsClicked: {
                panelRoot.showHelp = false
                panelRoot.showSettings = true
              }
            }

            PanelSeparator {
              visible: root.isReady && !panelRoot.showHelp && !panelRoot.showSettings
              width: parent.width
              foreground: root.foreground
            }

            Components.BrowseView {
              id: browse
              width: parent.width
              visible: root.isReady && !panelRoot.showHelp && !panelRoot.showSettings
              bar: root.bar
              service: root.svc
              strings: strings
              onFocusPanelRequested: Qt.callLater(function() { catcher.forceActiveFocus() })
            }
          }
        }
      }
    }
  }
}

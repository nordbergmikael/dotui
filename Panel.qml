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
  readonly property color barForeground: bar && bar.barForeground ? bar.barForeground : foreground
  readonly property color dim: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property int volumeStep: Math.max(1, Math.min(20, Number(setting("volumeStep", 5)) || 5))

  readonly property bool isConnected: !!(svc && svc.connectionState === "connected")
  readonly property bool isLoggedIn: !!(svc && svc.loggedIn)
  readonly property bool isPlaying: !!(svc && svc.isPlaying)
  readonly property bool isReady: isConnected && isLoggedIn

  implicitWidth: barRow.implicitWidth
  implicitHeight: barButton.implicitHeight

  property bool peekVisible: false
  property string peekLabel: ""
  property string _lastPeekUri: ""
  property bool _peekInitialized: false

  function maybeTriggerPeek() {
    if (!svc) return
    var uri = String(svc.trackUri || "")
    var title = String(svc.trackTitle || "")
    if (!svc.isPlaying) {
      peekVisible = false
      peekTimer.stop()
      return
    }
    if (uri === "" || title === "") return
    if (!_peekInitialized) {
      _lastPeekUri = uri
      _peekInitialized = true
      return
    }
    if (uri === _lastPeekUri) return
    _lastPeekUri = uri
    if (svc.barTrackPeek && !root.opened && !root.vertical && !Style.reduceMotion) {
      var artist = String(svc.trackArtist || "")
      peekLabel = Sanitize.plainText(artist !== "" ? (title + " — " + artist) : title, 80)
      peekVisible = true
      peekTimer.restart()
    }
  }

  Timer {
    id: peekTimer
    interval: 4500
    repeat: false
    onTriggered: root.peekVisible = false
  }

  Connections {
    target: root.svc
    function onTrackUriChanged() { root.maybeTriggerPeek() }
    function onTrackTitleChanged() { root.maybeTriggerPeek() }
    function onIsPlayingChanged() { root.maybeTriggerPeek() }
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
    if (!svc || svc.connectionState === "disconnected") return Sanitize.plainText(strings.t("tooltip.disconnected"))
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

  Row {
    id: barRow
    spacing: 0

    BarIconButton {
      id: barButton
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
      clip: true
      visible: !root.vertical && width > 0.5
      height: barButton.implicitHeight
      width: root.peekVisible ? Math.min(Style.space(220), peekText.implicitWidth + Style.space(10)) : 0

      Behavior on width {
        NumberAnimation { duration: Style.duration(220); easing.type: Easing.OutCubic }
      }

      Components.PlainText {
        id: peekText
        anchors.verticalCenter: parent.verticalCenter
        x: Style.space(4)
        width: Math.min(implicitWidth, Style.space(210))
        text: root.peekLabel
        color: root.barForeground
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
      }

      MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: root.toggle()
      }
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
        width: parent ? parent.width : Style.space(420)
        implicitHeight: bodyCol.implicitHeight

        PanelKeyCatcher {
          id: catcher
          anchors.fill: parent
          blocked: browse.inputFocused

          onCloseRequested: {
            if (panelRoot.showHelp) {
              panelRoot.showHelp = false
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
              panelRoot.showHelp = !panelRoot.showHelp
              return
            }
            if (!root.isReady || !root.svc || panelRoot.showHelp) return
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

            Components.SetupView {
              width: parent.width
              visible: !root.isReady && !panelRoot.showHelp
              bar: root.bar
              service: root.svc
              strings: strings
            }

            Components.NowPlayingHero {
              width: parent.width
              visible: root.isReady && !panelRoot.showHelp
              bar: root.bar
              service: root.svc
              strings: strings
              onArtistClicked: function(artistName) { browse.searchArtist(artistName) }
            }

            PanelSeparator {
              visible: root.isReady && !panelRoot.showHelp
              width: parent.width
              foreground: root.foreground
            }

            Components.BrowseView {
              id: browse
              width: parent.width
              visible: root.isReady && !panelRoot.showHelp
              bar: root.bar
              service: root.svc
              strings: strings
            }
          }
        }
      }
    }
  }
}

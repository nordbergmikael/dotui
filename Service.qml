import QtQuick
import Quickshell.Io

// Shared single-instance service mounted by omarchy-shell across all monitors.
// Supervises backend/spotui_bridge.py over NDJSON stdin/stdout and exposes
// reactive Soloist playback, auth, and queue state to Panel.qml.
QtObject {
  id: root

  property var shell: null
  property var manifest: null

  // Connection state
  property string connectionState: "disconnected"
  property string connectionReason: ""
  property string endpoint: ""

  // Auth & device state
  property bool loggedIn: false
  property bool isActiveDevice: false
  property string deviceName: ""

  // Playback state
  property string playbackStatus: "idle"
  readonly property bool isPlaying: playbackStatus === "playing"
  property string trackUri: ""
  property string trackTitle: ""
  property string trackArtist: ""
  property string trackAlbum: ""
  property string trackArtUrl: ""
  property int durationMs: 0

  property string contextUri: ""
  property string contextName: ""
  property string contextType: ""

  // Anchor + interpolated timeline position
  property int basePositionMs: 0
  property double baseTimestampMs: 0
  property real playbackSpeed: 1.0
  property int positionMs: 0

  property int volume: 40
  property bool shuffle: false
  property string repeatMode: "off"
  property var queueItems: []
  property string lastError: ""

  // Active settings forwarded to bridge
  property string soloistDataDir: ""
  property string wsEndpoint: ""

  // Only run local 500ms timeline interpolation while at least one panel is open
  // and playback is actively running.
  property int openPanelCount: 0

  readonly property string bridgePath: String(Qt.resolvedUrl("backend/spotui_bridge.py")).replace(/^file:\/\//, "")

  function registerPanelOpen(isOpen) {
    openPanelCount = Math.max(0, openPanelCount + (isOpen ? 1 : -1))
    if (isOpen) updateInterpolatedPosition()
  }

  function configure(settings) {
    if (!settings) return
    var nextDir = String(settings.soloistDataDir || "").trim()
    var nextEp = String(settings.wsEndpoint || "").trim()
    if (nextDir === soloistDataDir && nextEp === wsEndpoint) return
    soloistDataDir = nextDir
    wsEndpoint = nextEp
    sendCommand({
      action: "configure",
      soloistDataDir: soloistDataDir,
      wsEndpoint: wsEndpoint
    })
  }

  function sendCommand(payload) {
    if (!bridgeProcess.running) return false
    try {
      bridgeProcess.write(JSON.stringify(payload) + "\n")
      return true
    } catch (e) {
      return false
    }
  }

  function play(uri) {
    if (uri && String(uri).trim() !== "") sendCommand({ action: "play", uri: String(uri).trim() })
    else sendCommand({ action: "play" })
  }
  function pause() { sendCommand({ action: "pause" }) }
  function resume() { sendCommand({ action: "resume" }) }
  function playPause() { sendCommand({ action: "play_pause" }) }
  function next() { sendCommand({ action: "next" }) }
  function prev() { sendCommand({ action: "prev" }) }
  function seek(ms) {
    var clamped = Math.max(0, Math.min(durationMs > 0 ? durationMs : 0, Math.round(Number(ms) || 0)))
    basePositionMs = clamped
    baseTimestampMs = Date.now()
    positionMs = clamped
    sendCommand({ action: "seek", position_ms: clamped })
  }
  function setVolume(vol) {
    var clamped = Math.max(0, Math.min(100, Math.round(Number(vol) || 0)))
    volume = clamped
    sendCommand({ action: "set_volume", volume: clamped })
  }
  function adjustVolume(delta) {
    var d = Math.round(Number(delta) || 0)
    if (d === 0) return
    setVolume(volume + d)
  }
  function toggleShuffle() { sendCommand({ action: "set_shuffle", enabled: !shuffle }) }
  function setRepeat(mode) { sendCommand({ action: "set_repeat", mode: String(mode || "off") }) }
  function cycleRepeat() { sendCommand({ action: "cycle_repeat" }) }
  function addToQueue(uri) {
    if (uri && String(uri).trim() !== "") sendCommand({ action: "add_to_queue", uri: String(uri).trim() })
  }
  function activate() { sendCommand({ action: "activate" }) }
  function deactivate() { sendCommand({ action: "deactivate" }) }
  function refreshQueue() { sendCommand({ action: "get_queue" }) }
  function reconnect() { sendCommand({ action: "reconnect" }) }

  function updateInterpolatedPosition() {
    if (!isPlaying || baseTimestampMs <= 0) {
      positionMs = basePositionMs
      return
    }
    var elapsed = Math.max(0, Date.now() - baseTimestampMs) * playbackSpeed
    var nextPos = Math.round(basePositionMs + elapsed)
    if (durationMs > 0) nextPos = Math.min(durationMs, nextPos)
    positionMs = nextPos
  }

  function handleBridgeLine(line) {
    var text = String(line || "").trim()
    if (!text) return
    var msg
    try {
      msg = JSON.parse(text)
    } catch (e) {
      return
    }
    if (!msg || typeof msg !== "object") return

    if (msg.event === "status") {
      connectionState = String(msg.connection || "disconnected")
      connectionReason = String(msg.reason || "")
      endpoint = String(msg.endpoint || "")
      if (connectionState === "connected") lastError = ""
      return
    }

    if (msg.event === "command_error") {
      lastError = String(msg.message || "")
      return
    }

    if (msg.event === "state" && msg.data && typeof msg.data === "object") {
      var d = msg.data
      loggedIn = !!d.loggedIn
      isActiveDevice = !!d.isActiveDevice
      deviceName = String(d.deviceName || "")
      playbackStatus = String(d.playbackStatus || "idle")
      if (playbackStatus === "playing") lastError = ""
      trackUri = String(d.trackUri || "")
      trackTitle = String(d.trackTitle || "")
      trackArtist = String(d.trackArtist || "")
      trackAlbum = String(d.trackAlbum || "")
      trackArtUrl = String(d.trackArtUrl || "")
      durationMs = Math.max(0, Number(d.durationMs) || 0)
      contextUri = String(d.contextUri || "")
      contextName = String(d.contextName || "")
      contextType = String(d.contextType || "")
      basePositionMs = Math.max(0, Number(d.positionMs) || 0)
      baseTimestampMs = Number(d.positionTimestampMs) > 0 ? Number(d.positionTimestampMs) : Date.now()
      playbackSpeed = Number(d.speed) > 0 ? Number(d.speed) : 1.0
      volume = Math.max(0, Math.min(100, Number(d.volume) || 0))
      shuffle = !!d.shuffle
      repeatMode = String(d.repeatMode || "off")
      queueItems = Array.isArray(d.queueItems) ? d.queueItems : []
      updateInterpolatedPosition()
    }
  }

  property Process bridgeProcess: Process {
    running: true
    stdinEnabled: true
    command: ["python3", "-u", root.bridgePath]

    stdout: SplitParser {
      onRead: function(line) { root.handleBridgeLine(line) }
    }

    stderr: SplitParser {
      onRead: function(line) {
        var msg = String(line || "").trim()
        if (msg) console.warn("spotui_bridge:", msg)
      }
    }

    onStarted: {
      if (root.soloistDataDir !== "" || root.wsEndpoint !== "") {
        root.sendCommand({
          action: "configure",
          soloistDataDir: root.soloistDataDir,
          wsEndpoint: root.wsEndpoint
        })
      }
    }

    onExited: function(exitCode) {
      root.connectionState = "disconnected"
      root.connectionReason = "bridge_exited"
      restartTimer.restart()
    }
  }

  property Timer restartTimer: Timer {
    interval: 3000
    repeat: false
    onTriggered: {
      if (!bridgeProcess.running) bridgeProcess.running = true
    }
  }

  property Timer positionTimer: Timer {
    interval: 500
    repeat: true
    running: root.isPlaying && root.openPanelCount > 0
    onTriggered: root.updateInterpolatedPosition()
  }

  Component.onDestruction: {
    restartTimer.stop()
    positionTimer.stop()
    bridgeProcess.running = false
  }
}

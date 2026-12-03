import QtQuick
import Quickshell.Io

// Shared single-instance service mounted by omarchy-shell across all monitors.
// Supervises backend/dotui_bridge.py over NDJSON stdin/stdout and exposes
// reactive Soloist playback, auth, queue, and Spotify Web API browse state.
QtObject {
  id: root

  property var shell: null
  property var manifest: null

  // Connection state
  property string connectionState: "disconnected"
  property string connectionReason: ""
  property string endpoint: ""

  // Soloist binary build / 90-day expiration state
  property string soloistVersion: ""
  property string soloistExpiresDate: ""
  property int soloistDaysRemaining: -1
  property bool soloistExpiringSoon: false
  property bool soloistExpired: false

  // Soloist auth & device state
  property bool loggedIn: false
  property bool isActiveDevice: false
  property string deviceName: ""

  // Playback state
  property string playbackStatus: "idle"
  readonly property bool isPlaying: playbackStatus === "playing"
  property string trackUri: ""
  property string trackTitle: ""
  property string trackArtist: ""
  property string trackPrimaryArtist: ""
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
  property int _preMuteVolume: 40
  property bool shuffle: false
  property string repeatMode: "off"
  property var queueItems: []
  property string lastQueuedUri: ""
  property string lastError: ""

  // Real-time PipeWire audio meter & format state
  property var meterBars: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
  property var meterPeaks: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
  property var meterMini: [0, 0, 0, 0]
  property string audioFormatLabel: ""
  property double _lastVolumeWriteMs: 0

  // Visual / CPU-control settings
  property string visualizerMode: "bars"
  property bool barVisualizer: true
  property bool barTrackPeek: true
  property bool ambientGlow: true
  property bool showAudioFormat: true
  property int volumeStep: 5
  property bool pauseOnLock: false
  property bool _lastPauseOnLockSent: false
  property bool reduceMotion: false
  property var _savedPrefs: ({})
  property var _lastShellSettings: ({})
  property bool _hasShellSettings: false
  property bool _lastMeterEnabled: false
  property bool _lastMeterHighRate: false

  // Current track saved (Liked Songs) state
  property bool trackSaved: false
  property bool trackSavedPending: false
  property string _checkedSavedUri: ""
  property int _latestSavedReq: 0
  property string _lastNotifiedTrackUri: ""
  property bool _hasSeenInitialTrack: false

  signal trackChanged(string uri, string title, string artist)

  // Spotify Web API auth state
  property bool webHasClientId: false
  property string webClientId: ""
  property int webRedirectPort: 8888
  property string webRedirectUri: "http://127.0.0.1:8888/callback"
  property bool webAuthenticated: false
  property bool webHasLibraryModify: false
  property bool webAuthorizing: false
  property string webAuthError: ""
  property string webError: ""

  // Web API browse data
  property var playlists: []
  property var pinnedPlaylists: []
  property bool pinPending: false
  property string pinError: ""
  property bool playlistsLoading: false
  property bool playlistsHasMore: false
  property int playlistsNextOffset: 0

  readonly property var displayPlaylists: {
    var out = []
    var seen = ({})
    var pl = Array.isArray(playlists) ? playlists : []
    for (var i = 0; i < pl.length; i++) {
      if (pl[i] && pl[i].isLiked) {
        out.push(pl[i])
        if (pl[i].id) seen[String(pl[i].id)] = true
      }
    }
    var pin = Array.isArray(pinnedPlaylists) ? pinnedPlaylists : []
    for (var j = 0; j < pin.length; j++) {
      var pItem = pin[j]
      if (pItem && pItem.id && !seen[String(pItem.id)]) {
        seen[String(pItem.id)] = true
        out.push(pItem)
      }
    }
    for (var k = 0; k < pl.length; k++) {
      var item = pl[k]
      if (!item || item.isLiked) continue
      if (item.id && seen[String(item.id)]) continue
      out.push(item)
    }
    return out
  }

  property string searchQuery: ""
  property string searchTypeFilter: "all"
  property var searchTracks: []
  property var searchArtists: []
  property var searchAlbums: []
  property var searchPlaylists: []
  property bool searchHasMore: false
  property int searchNextOffset: 0
  property bool searchLoading: false

  property string libraryKind: "liked"
  property var libraryItems: []
  property bool libraryLoading: false
  property bool libraryHasMore: false
  property int libraryNextOffset: 0
  property string libraryNextAfter: ""

  // Drill-down detail view (playlist / artist / album)
  property string detailKind: ""
  property string detailId: ""
  property string detailTitle: ""
  property string detailUri: ""
  property var detailItems: []
  property var detailAlbums: []
  property bool detailRestricted: false
  property bool detailHasMore: false
  property int detailNextOffset: 0
  property bool detailLoading: false

  // Active settings forwarded to bridge
  property string soloistDataDir: ""
  property string wsEndpoint: ""
  property string configClientId: ""
  property int configRedirectPort: 8888

  property int openPanelCount: 0
  property int _reqSeq: 0
  property int _latestPlaylistsReq: 0
  property int _latestSearchReq: 0
  property int _latestLibraryReq: 0
  property int _latestDetailReq: 0
  property var _pendingAppend: ({})

  readonly property string bridgePath: String(Qt.resolvedUrl("backend/dotui_bridge.py")).replace(/^file:\/\//, "")

  function nextReqId() {
    _reqSeq += 1
    return _reqSeq
  }

  function registerPanelOpen(isOpen) {
    openPanelCount = Math.max(0, openPanelCount + (isOpen ? 1 : -1))
    if (isOpen) {
      updateInterpolatedPosition()
      checkCurrentTrackSaved()
    } else if (openPanelCount === 0) {
      setLastError("")
    }
    syncMeterState()
  }

  function setLastError(msg) {
    var text = String(msg || "")
    lastError = text
    if (text !== "") errorClearTimer.restart()
    else errorClearTimer.stop()
  }

  function setReduceMotion(reduced) {
    var next = !!reduced
    if (next === reduceMotion) return
    reduceMotion = next
    syncMeterState()
  }

  function applyEffectivePrefs() {
    var s = _lastShellSettings || ({})
    var p = _savedPrefs || ({})

    var vmRaw = p.visualizerMode !== undefined ? p.visualizerMode : (s.visualizerMode !== undefined ? s.visualizerMode : "bars")
    visualizerMode = String(vmRaw || "bars").toLowerCase() === "off" ? "off" : "bars"
    if (visualizerMode === "off") {
      meterBars = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
      meterPeaks = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    }
    barVisualizer = p.barVisualizer !== undefined ? !!p.barVisualizer : (s.barVisualizer !== undefined ? !!s.barVisualizer : true)
    barTrackPeek = p.barTrackPeek !== undefined ? !!p.barTrackPeek : (s.barTrackPeek !== undefined ? !!s.barTrackPeek : true)
    ambientGlow = p.ambientGlow !== undefined ? !!p.ambientGlow : (s.ambientGlow !== undefined ? !!s.ambientGlow : true)
    showAudioFormat = p.showAudioFormat !== undefined ? !!p.showAudioFormat : (s.showAudioFormat !== undefined ? !!s.showAudioFormat : true)
    var vsRaw = p.volumeStep !== undefined ? p.volumeStep : (s.volumeStep !== undefined ? s.volumeStep : 5)
    volumeStep = Math.max(1, Math.min(20, Math.round(Number(vsRaw) || 5)))
    pauseOnLock = p.pauseOnLock !== undefined ? !!p.pauseOnLock : (s.pauseOnLock !== undefined ? !!s.pauseOnLock : false)
    syncMeterState()
    syncPauseOnLock()
  }

  function syncPauseOnLock(force) {
    if (!force && pauseOnLock === _lastPauseOnLockSent) return
    _lastPauseOnLockSent = pauseOnLock
    sendCommand({ action: "set_pause_on_lock", enabled: pauseOnLock })
  }

  function setPref(key, value) {
    var next = ({})
    var prev = _savedPrefs || ({})
    for (var k in prev) next[k] = prev[k]
    next[key] = value
    _savedPrefs = next
    applyEffectivePrefs()
    var patch = ({})
    patch[key] = value
    sendCommand({ action: "save_prefs", prefs: patch })
  }

  function cycleVisualizerMode() {
    setPref("visualizerMode", (visualizerMode === "bars") ? "off" : "bars")
  }

  function syncMeterState(force) {
    var needPanel = openPanelCount > 0 && visualizerMode !== "off"
    var needBar = barVisualizer
    var enabled = isPlaying && !reduceMotion && (needPanel || needBar)
    var highRate = needPanel
    if (!force && enabled === _lastMeterEnabled && highRate === _lastMeterHighRate) return
    _lastMeterEnabled = enabled
    _lastMeterHighRate = highRate
    sendCommand({ action: "meter_configure", enabled: enabled, highRate: highRate })
  }

  onIsPlayingChanged: syncMeterState()

  function configure(settings) {
    if (!settings) return
    var nextDir = String(settings.soloistDataDir || "").trim()
    var nextEp = String(settings.wsEndpoint || "").trim()
    var nextCid = String(settings.clientId || "").trim()
    var nextPort = Number(settings.redirectPort) || 8888
    if (nextPort < 1024 || nextPort > 65535) nextPort = 8888

    if (nextDir !== soloistDataDir || nextEp !== wsEndpoint) {
      soloistDataDir = nextDir
      wsEndpoint = nextEp
      sendCommand({
        action: "configure",
        soloistDataDir: soloistDataDir,
        wsEndpoint: wsEndpoint
      })
    }

    if (nextCid !== configClientId || nextPort !== configRedirectPort) {
      configClientId = nextCid
      configRedirectPort = nextPort
      sendCommand({
        action: "web_configure",
        clientId: configClientId,
        redirectPort: configRedirectPort
      })
    }

    var prefKeys = ["visualizerMode", "barVisualizer", "barTrackPeek", "ambientGlow", "showAudioFormat", "volumeStep", "pauseOnLock"]
    if (_hasShellSettings) {
      var prevS = _lastShellSettings || ({})
      var patch = ({})
      var hasPatch = false
      for (var i = 0; i < prefKeys.length; i++) {
        var pk = prefKeys[i]
        if (settings[pk] !== undefined && settings[pk] !== prevS[pk]) {
          patch[pk] = settings[pk]
          hasPatch = true
        }
      }
      if (hasPatch) {
        var merged = ({})
        var curP = _savedPrefs || ({})
        for (var ek in curP) merged[ek] = curP[ek]
        for (var nk in patch) merged[nk] = patch[nk]
        _savedPrefs = merged
        sendCommand({ action: "save_prefs", prefs: patch })
      }
    }

    var snapS = ({})
    for (var j = 0; j < prefKeys.length; j++) {
      var sk = prefKeys[j]
      if (settings[sk] !== undefined) snapS[sk] = settings[sk]
    }
    _lastShellSettings = snapS
    _hasShellSettings = true
    applyEffectivePrefs()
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

  // Soloist WebSocket playback controls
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
    if (durationMs <= 0) return
    var clamped = Math.max(0, Math.min(durationMs, Math.round(Number(ms) || 0)))
    basePositionMs = clamped
    baseTimestampMs = Date.now()
    positionMs = clamped
    sendCommand({ action: "seek", position_ms: clamped })
  }
  function setVolume(vol) {
    var clamped = Math.max(0, Math.min(100, Math.round(Number(vol) || 0)))
    volume = clamped
    _lastVolumeWriteMs = Date.now()
    sendCommand({ action: "set_volume", volume: clamped })
  }
  function adjustVolume(delta) {
    var d = Math.round(Number(delta) || 0)
    if (d === 0) return
    setVolume(volume + d)
  }
  function toggleMute() {
    if (volume > 0) {
      _preMuteVolume = volume
      setVolume(0)
    } else {
      setVolume(_preMuteVolume > 0 ? _preMuteVolume : 40)
    }
  }
  function toggleShuffle() { sendCommand({ action: "set_shuffle", enabled: !shuffle }) }
  function setRepeat(mode) { sendCommand({ action: "set_repeat", mode: String(mode || "off") }) }
  function cycleRepeat() { sendCommand({ action: "cycle_repeat" }) }
  function addToQueue(uri) {
    var clean = String(uri || "").trim()
    if (clean === "") return
    lastQueuedUri = clean
    queueFeedbackTimer.restart()
    sendCommand({ action: "add_to_queue", uri: clean })
  }
  function activate() { sendCommand({ action: "activate" }) }
  function deactivate() { sendCommand({ action: "deactivate" }) }
  function refreshQueue() { sendCommand({ action: "get_queue", limit: 20 }) }
  function reconnect() { sendCommand({ action: "reconnect" }) }
  function openSoloistDownloads() { sendCommand({ action: "open_soloist_downloads" }) }
  function copyText(text) {
    var s = String(text || "")
    if (s !== "") sendCommand({ action: "copy_text", text: s })
  }

  // Spotify Web API auth controls
  function saveClientId(id) { sendCommand({ action: "web_set_client_id", clientId: String(id || "").trim() }) }
  function startWebLogin(clientId) {
    var cid = String(clientId || "").trim()
    sendCommand({ action: "web_login", clientId: cid })
  }
  function cancelWebLogin() { sendCommand({ action: "web_cancel_login" }) }
  function logoutWeb() {
    sendCommand({ action: "web_logout" })
    playlists = []
    searchTracks = []
    searchArtists = []
    searchAlbums = []
    searchPlaylists = []
    libraryItems = []
    trackSaved = false
    trackSavedPending = false
    _checkedSavedUri = ""
    closeDetail()
  }

  function checkCurrentTrackSaved(force) {
    if (!webAuthenticated || openPanelCount <= 0) return
    var uri = String(trackUri || "").trim()
    if (uri.indexOf("spotify:track:") !== 0) {
      trackSaved = false
      _checkedSavedUri = ""
      return
    }
    if (!force && uri === _checkedSavedUri) return
    _checkedSavedUri = uri
    var reqId = nextReqId()
    _latestSavedReq = reqId
    sendCommand({ action: "web_check_saved", requestId: reqId, uri: uri })
  }

  function toggleTrackSaved() {
    if (!webAuthenticated || trackSavedPending) return
    var uri = String(trackUri || "").trim()
    if (uri.indexOf("spotify:track:") !== 0) return
    var nextSaved = !trackSaved
    trackSaved = nextSaved
    trackSavedPending = true
    setLastError("")
    var reqId = nextReqId()
    _latestSavedReq = reqId
    sendCommand({ action: "web_toggle_saved", requestId: reqId, uri: uri, saved: nextSaved })
  }

  // Spotify Web API browse calls
  function pinPlaylist(input, title) {
    pinPending = true
    pinError = ""
    sendCommand({
      action: "pin_playlist",
      input: String(input || "").trim(),
      title: String(title || "").trim()
    })
  }

  function unpinPlaylist(playlistId) {
    var pid = String(playlistId || "").trim()
    if (!pid) return
    sendCommand({ action: "unpin_playlist", playlistId: pid })
  }

  function fetchPlaylists(append) {
    if (!webAuthenticated) return
    var reqId = nextReqId()
    _latestPlaylistsReq = reqId
    _pendingAppend[reqId] = !!append
    playlistsLoading = true
    webError = ""
    sendCommand({
      action: "web_playlists",
      requestId: reqId,
      offset: append ? playlistsNextOffset : 0
    })
  }

  function openPlaylist(id, title, uri, append) {
    if (!webAuthenticated) return
    var reqId = nextReqId()
    _latestDetailReq = reqId
    _pendingAppend[reqId] = !!append
    detailKind = "playlist"
    detailId = String(id || "")
    detailTitle = String(title || "")
    detailUri = String(uri || "")
    if (!append) {
      detailItems = []
      detailAlbums = []
      detailRestricted = false
      detailHasMore = false
      detailNextOffset = 0
    }
    detailLoading = true
    webError = ""
    sendCommand({
      action: "web_playlist_items",
      requestId: reqId,
      playlistId: detailId,
      offset: append ? detailNextOffset : 0
    })
  }

  function openArtist(id, title, uri) {
    if (!webAuthenticated) return
    var reqId = nextReqId()
    _latestDetailReq = reqId
    _pendingAppend[reqId] = false
    detailKind = "artist"
    detailId = String(id || "")
    detailTitle = String(title || "")
    detailUri = String(uri || "")
    detailItems = []
    detailAlbums = []
    detailRestricted = false
    detailHasMore = false
    detailNextOffset = 0
    detailLoading = true
    webError = ""
    sendCommand({
      action: "web_artist_detail",
      requestId: reqId,
      artistId: detailId
    })
  }

  function openAlbum(id, title, uri, append) {
    if (!webAuthenticated) return
    var reqId = nextReqId()
    _latestDetailReq = reqId
    _pendingAppend[reqId] = !!append
    detailKind = "album"
    detailId = String(id || "")
    detailTitle = String(title || "")
    detailUri = String(uri || "")
    if (!append) {
      detailItems = []
      detailAlbums = []
      detailRestricted = false
      detailHasMore = false
      detailNextOffset = 0
    }
    detailLoading = true
    webError = ""
    sendCommand({
      action: "web_album_tracks",
      requestId: reqId,
      albumId: detailId,
      offset: append ? detailNextOffset : 0
    })
  }

  function closeDetail() {
    detailKind = ""
    detailId = ""
    detailTitle = ""
    detailUri = ""
    detailItems = []
    detailAlbums = []
    detailRestricted = false
    detailHasMore = false
    detailNextOffset = 0
    detailLoading = false
  }

  function searchSpotify(query, typeFilter, append) {
    if (!webAuthenticated) return
    var q = String(query || "").trim()
    var tf = String(typeFilter || "all")
    searchQuery = q
    searchTypeFilter = tf
    if (!q) {
      searchTracks = []
      searchArtists = []
      searchAlbums = []
      searchPlaylists = []
      searchHasMore = false
      searchNextOffset = 0
      searchLoading = false
      return
    }
    var reqId = nextReqId()
    _latestSearchReq = reqId
    _pendingAppend[reqId] = !!append
    searchLoading = true
    webError = ""
    var typesParam = tf === "all" ? "track,artist,album,playlist" : tf
    sendCommand({
      action: "web_search",
      requestId: reqId,
      query: q,
      types: typesParam,
      limit: 10,
      offset: append ? searchNextOffset : 0
    })
  }

  function fetchLibrary(kind, append) {
    if (!webAuthenticated) return
    var k = String(kind || libraryKind || "liked")
    var changed = k !== libraryKind
    libraryKind = k
    if (changed || !append) {
      libraryItems = []
      libraryHasMore = false
      libraryNextOffset = 0
      libraryNextAfter = ""
    }
    var reqId = nextReqId()
    _latestLibraryReq = reqId
    _pendingAppend[reqId] = !!append && !changed
    libraryLoading = true
    webError = ""
    sendCommand({
      action: "web_library",
      requestId: reqId,
      kind: k,
      offset: append && !changed ? libraryNextOffset : 0,
      after: append && !changed ? libraryNextAfter : ""
    })
  }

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

  function handleWebResult(msg) {
    var reqId = Number(msg.requestId) || 0
    var kind = String(msg.kind || "")
    var err = String(msg.error || "")
    var data = msg.data && typeof msg.data === "object" ? msg.data : ({})
    var append = !!_pendingAppend[reqId]
    delete _pendingAppend[reqId]

    if (kind === "web_playlists" && reqId === _latestPlaylistsReq) {
      playlistsLoading = false
      if (err) { webError = err; return }
      var pItems = Array.isArray(data.items) ? data.items : []
      playlists = append ? playlists.concat(pItems) : pItems
      playlistsHasMore = !!data.hasMore
      playlistsNextOffset = Number(data.nextOffset) || playlists.length
      return
    }

    if (kind === "web_search" && reqId === _latestSearchReq) {
      searchLoading = false
      if (err) { webError = err; return }
      var tr = Array.isArray(data.tracks) ? data.tracks : []
      var ar = Array.isArray(data.artists) ? data.artists : []
      var al = Array.isArray(data.albums) ? data.albums : []
      var pl = Array.isArray(data.playlists) ? data.playlists : []
      searchTracks = append ? searchTracks.concat(tr) : tr
      searchArtists = append ? searchArtists.concat(ar) : ar
      searchAlbums = append ? searchAlbums.concat(al) : al
      searchPlaylists = append ? searchPlaylists.concat(pl) : pl
      var hm = data.hasMore || ({})
      searchHasMore = !!(hm.tracks || hm.artists || hm.albums || hm.playlists)
      searchNextOffset = Number(data.nextOffset) || 10
      return
    }

    if (kind === "web_library" && reqId === _latestLibraryReq) {
      libraryLoading = false
      if (err) { webError = err; return }
      var lItems = Array.isArray(data.items) ? data.items : []
      libraryItems = append ? libraryItems.concat(lItems) : lItems
      libraryHasMore = !!data.hasMore
      libraryNextOffset = Number(data.nextOffset) || libraryItems.length
      libraryNextAfter = String(data.nextAfter || "")
      return
    }

    if ((kind === "web_playlist_items" || kind === "web_artist_detail" || kind === "web_album_tracks") && reqId === _latestDetailReq) {
      detailLoading = false
      if (err) { webError = err; return }
      if (kind === "web_artist_detail") {
        detailItems = Array.isArray(data.tracks) ? data.tracks : []
        detailAlbums = Array.isArray(data.albums) ? data.albums : []
        detailRestricted = false
        detailHasMore = false
      } else {
        var dItems = Array.isArray(data.items) ? data.items : []
        detailItems = append ? detailItems.concat(dItems) : dItems
        detailRestricted = !!data.restricted
        detailHasMore = !!data.hasMore
        detailNextOffset = Number(data.nextOffset) || detailItems.length
      }
      return
    }

    if (kind === "web_check_saved" && reqId === _latestSavedReq) {
      if (!err && String(data.uri || "") === String(trackUri || "")) {
        trackSaved = !!data.saved
      }
      return
    }

    if (kind === "web_toggle_saved" && reqId === _latestSavedReq) {
      trackSavedPending = false
      if (err) {
        trackSaved = !trackSaved
        setLastError(err)
        return
      }
      if (String(data.uri || "") === String(trackUri || "")) {
        trackSaved = !!data.saved
      }
    }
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
      if (connectionState === "connected") setLastError("")
      if (connectionState === "disconnected") audioFormatLabel = ""
      return
    }

    if (msg.event === "audio_meter" && msg.data && typeof msg.data === "object") {
      var m = msg.data
      if (Array.isArray(m.mini)) meterMini = m.mini
      if (openPanelCount > 0 && visualizerMode === "bars") {
        if (Array.isArray(m.bars)) meterBars = m.bars
        if (Array.isArray(m.peaks)) meterPeaks = m.peaks
      }
      return
    }

    if (msg.event === "audio_format" && msg.data && typeof msg.data === "object") {
      audioFormatLabel = String(msg.data.label || "")
      return
    }

    if (msg.event === "command_error") {
      setLastError(String(msg.message || ""))
      return
    }

    if (msg.event === "web_auth" && msg.data && typeof msg.data === "object") {
      var a = msg.data
      webHasClientId = !!a.hasClientId
      webClientId = String(a.clientId || "")
      webRedirectPort = Number(a.redirectPort) || 8888
      webRedirectUri = String(a.redirectUri || "http://127.0.0.1:8888/callback")
      webAuthenticated = !!a.authenticated
      webHasLibraryModify = !!a.hasLibraryModify
      webAuthorizing = !!a.authorizing
      webAuthError = String(a.error || "")
      return
    }

    if (msg.event === "web_result") {
      handleWebResult(msg)
      return
    }

    if (msg.event === "pinned_playlists" && msg.data && typeof msg.data === "object") {
      pinnedPlaylists = Array.isArray(msg.data.items) ? msg.data.items : []
      return
    }

    if (msg.event === "pin_result") {
      pinPending = false
      pinError = msg.ok ? "" : String(msg.error || "")
      return
    }

    if (msg.event === "prefs" && msg.data && typeof msg.data === "object") {
      _savedPrefs = msg.data
      applyEffectivePrefs()
      return
    }

    if (msg.event === "soloist_build" && msg.data && typeof msg.data === "object") {
      var b = msg.data
      soloistVersion = String(b.version || "")
      soloistExpiresDate = String(b.expiresDate || "")
      soloistDaysRemaining = b.daysRemaining !== undefined ? Number(b.daysRemaining) : -1
      soloistExpiringSoon = !!b.expiringSoon
      soloistExpired = !!b.expired
      return
    }

    if (msg.event === "state" && msg.data && typeof msg.data === "object") {
      var d = msg.data
      loggedIn = !!d.loggedIn
      isActiveDevice = !!d.isActiveDevice
      deviceName = String(d.deviceName || "")
      playbackStatus = String(d.playbackStatus || "idle")
      if (playbackStatus === "playing") setLastError("")
      var prevUri = trackUri
      trackUri = String(d.trackUri || "")
      trackTitle = String(d.trackTitle || "")
      trackArtist = String(d.trackArtist || "")
      trackPrimaryArtist = String(d.trackPrimaryArtist || d.trackArtist || "")
      trackAlbum = String(d.trackAlbum || "")
      if (trackUri !== prevUri) {
        trackSaved = false
        _checkedSavedUri = ""
        if (openPanelCount > 0 && webAuthenticated) checkCurrentTrackSaved()
      }
      if (trackUri !== "" && trackTitle !== "") {
        if (!_hasSeenInitialTrack) {
          _lastNotifiedTrackUri = trackUri
          _hasSeenInitialTrack = true
        } else if (playbackStatus === "playing" && trackUri !== _lastNotifiedTrackUri) {
          _lastNotifiedTrackUri = trackUri
          root.trackChanged(trackUri, trackTitle, trackArtist)
        }
      }
      trackArtUrl = String(d.trackArtUrl || "")
      durationMs = Math.max(0, Number(d.durationMs) || 0)
      contextUri = String(d.contextUri || "")
      contextName = String(d.contextName || "")
      contextType = String(d.contextType || "")
      basePositionMs = Math.max(0, Number(d.positionMs) || 0)
      baseTimestampMs = Number(d.positionTimestampMs) > 0 ? Number(d.positionTimestampMs) : Date.now()
      playbackSpeed = d.speed !== undefined ? Math.max(0, Number(d.speed) || 0) : 1.0
      if (Date.now() - _lastVolumeWriteMs > 300) {
        volume = Math.max(0, Math.min(100, Number(d.volume) || 0))
      }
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
        if (msg) console.warn("dotui_bridge:", msg)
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
      root.sendCommand({
        action: "web_configure",
        clientId: root.configClientId,
        redirectPort: root.configRedirectPort
      })
      root.syncMeterState(true)
      root.syncPauseOnLock(true)
    }

    onExited: function(exitCode) {
      root.connectionState = "disconnected"
      root.connectionReason = "bridge_exited"
      root._pendingAppend = ({})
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

  property Timer queueFeedbackTimer: Timer {
    interval: 1100
    repeat: false
    onTriggered: root.lastQueuedUri = ""
  }

  property Timer errorClearTimer: Timer {
    interval: 6000
    repeat: false
    onTriggered: root.lastError = ""
  }

  Component.onDestruction: {
    restartTimer.stop()
    positionTimer.stop()
    queueFeedbackTimer.stop()
    errorClearTimer.stop()
    bridgeProcess.running = false
  }
}

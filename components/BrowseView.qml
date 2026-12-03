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

  property string activeTab: "playlists"
  property string searchTypeFilter: "all"
  property int cursorIndex: -1
  property bool showPinForm: false

  readonly property bool inDetail: !!(service && service.detailKind !== "")
  readonly property bool webAuthed: !!(service && service.webAuthenticated)
  readonly property bool inputFocused: searchInput.activeFocus || authCard.inputFocused || pinUrlInput.activeFocus || pinNameInput.activeFocus

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property var tabOrder: ["playlists", "search", "library", "queue"]

  function isCurrentTrack(item) {
    if (!service || !item || !item.uri) return false
    var cur = String(service.trackUri || "")
    return cur !== "" && String(item.uri) === cur
  }

  function isCurrentContext(item) {
    if (!service || !item) return false
    var ctx = String(service.contextUri || "")
    if (ctx === "") return false
    if (item.isLiked) return ctx.indexOf(":collection") !== -1
    return !!(item.uri && String(item.uri) === ctx)
  }

  spacing: Style.space(8)

  function focusSearch() {
    if (service && service.detailKind !== "") service.closeDetail()
    activeTab = "search"
    cursorIndex = -1
    if (webAuthed) {
      Qt.callLater(function() { searchInput.forceActiveFocus() })
    }
  }

  function searchArtist(artistName) {
    var q = String(artistName || "").trim()
    if (!q) return
    if (service && service.detailKind !== "") service.closeDetail()
    showPinForm = false
    activeTab = "search"
    searchTypeFilter = "artist"
    cursorIndex = -1
    searchInput.text = q
    searchDebounce.stop()
    if (service && webAuthed) {
      service.searchSpotify(q, "artist", false)
    }
  }

  function stepBack() {
    if (pinUrlInput.activeFocus || pinNameInput.activeFocus) {
      pinUrlInput.focus = false
      pinNameInput.focus = false
      showPinForm = false
      return true
    }
    if (showPinForm) {
      showPinForm = false
      return true
    }
    if (searchInput.activeFocus) {
      searchInput.focus = false
      return true
    }
    if (authCard.inputFocused) {
      authCard.clearInputFocus()
      return true
    }
    if (service && service.detailKind !== "") {
      service.closeDetail()
      cursorIndex = -1
      return true
    }
    return false
  }

  function cycleTab(direction) {
    var idx = tabOrder.indexOf(activeTab)
    if (idx < 0) idx = 0
    var nextIdx = (idx + direction + tabOrder.length) % tabOrder.length
    selectTab(tabOrder[nextIdx])
  }

  function selectTab(tab) {
    if (service && service.detailKind !== "") service.closeDetail()
    activeTab = tab
    cursorIndex = -1
    ensureTabLoaded()
  }

  function ensureTabLoaded() {
    if (!service) return
    if (activeTab === "queue") {
      service.refreshQueue()
      return
    }
    if (!service.webAuthenticated) return
    if (activeTab === "playlists" && service.playlists.length === 0 && !service.playlistsLoading) {
      service.fetchPlaylists(false)
    } else if (activeTab === "library" && service.libraryItems.length === 0 && !service.libraryLoading) {
      service.fetchLibrary(service.libraryKind || "liked", false)
    }
  }

  onWebAuthedChanged: {
    if (webAuthed) ensureTabLoaded()
  }

  // Flat list of items currently shown so keyboard Up/Down/Enter/q works everywhere
  readonly property var visibleSearchItems: {
    if (!service) return []
    var out = []
    if (searchTypeFilter === "all" || searchTypeFilter === "track") out = out.concat(service.searchTracks || [])
    if (searchTypeFilter === "all" || searchTypeFilter === "artist") out = out.concat(service.searchArtists || [])
    if (searchTypeFilter === "all" || searchTypeFilter === "album") out = out.concat(service.searchAlbums || [])
    if (searchTypeFilter === "all" || searchTypeFilter === "playlist") out = out.concat(service.searchPlaylists || [])
    return out
  }

  readonly property var activeListItems: {
    if (!service) return []
    if (activeTab === "queue") return service.queueItems || []
    if (!webAuthed) return []
    if (inDetail) {
      var dItems = service.detailItems || []
      if (service.detailKind === "artist") {
        return dItems.concat(service.detailAlbums || [])
      }
      return dItems
    }
    if (activeTab === "playlists") return service.displayPlaylists || []
    if (activeTab === "search") return visibleSearchItems
    if (activeTab === "library") return service.libraryItems || []
    return []
  }

  onCursorIndexChanged: {
    if (cursorIndex < 0) return
    if (inDetail) {
      var dCount = service && service.detailItems ? service.detailItems.length : 0
      if (cursorIndex < dCount) detailList.positionViewAtIndex(cursorIndex, ListView.Contain)
      else if (service && service.detailKind === "artist") {
        artistAlbumsList.positionViewAtIndex(cursorIndex - dCount, ListView.Contain)
      }
    } else if (activeTab === "playlists") {
      playlistsList.positionViewAtIndex(cursorIndex, ListView.Contain)
    } else if (activeTab === "search") {
      searchList.positionViewAtIndex(cursorIndex, ListView.Contain)
    } else if (activeTab === "library") {
      libraryList.positionViewAtIndex(cursorIndex, ListView.Contain)
    }
  }

  function handleHorizontal(dx) {
    if (!service || dx === 0) return
    if (inDetail) {
      if (dx < 0) {
        service.closeDetail()
        cursorIndex = -1
      }
      return
    }
    if (dx > 0 && cursorIndex >= 0 && cursorIndex < activeListItems.length) {
      var item = activeListItems[cursorIndex]
      var kind = item ? String(item.kind || "track") : "track"
      if (kind === "playlist" || kind === "artist" || kind === "album") {
        activateItem(item)
        return
      }
    }
    if (activeTab === "library" && webAuthed) {
      var libOrder = ["liked", "recent", "albums", "artists"]
      var lIdx = libOrder.indexOf(service.libraryKind || "liked")
      if (lIdx < 0) lIdx = 0
      var nextLib = libOrder[(lIdx + (dx > 0 ? 1 : -1) + libOrder.length) % libOrder.length]
      cursorIndex = -1
      service.fetchLibrary(nextLib, false)
    } else if (activeTab === "search" && webAuthed) {
      var filterOrder = ["all", "track", "artist", "album", "playlist"]
      var fIdx = filterOrder.indexOf(searchTypeFilter)
      if (fIdx < 0) fIdx = 0
      var nextFilter = filterOrder[(fIdx + (dx > 0 ? 1 : -1) + filterOrder.length) % filterOrder.length]
      searchTypeFilter = nextFilter
      cursorIndex = -1
      if (searchInput.text.trim() !== "") service.searchSpotify(searchInput.text, nextFilter, false)
    }
  }

  function moveCursor(dy) {
    var count = activeListItems.length
    if (count === 0) {
      cursorIndex = -1
      return
    }
    if (cursorIndex < 0) cursorIndex = 0
    else cursorIndex = Math.max(0, Math.min(count - 1, cursorIndex + dy))
  }

  function activateItem(item) {
    if (!service || !item) return
    var kind = String(item.kind || "track")
    if (kind === "playlist") {
      var pTitle = item.isLiked ? (root.strings ? root.strings.t("browse.likedSongs") : "Liked Songs") : item.title
      service.openPlaylist(item.id, pTitle, item.uri, false)
    } else if (kind === "artist") {
      service.openArtist(item.id, item.title, item.uri)
    } else if (kind === "album") {
      service.openAlbum(item.id, item.title, item.uri, false)
    } else if (item.uri) {
      service.play(item.uri)
    }
  }

  function activateCursor() {
    if (inDetail && service && service.detailRestricted && service.detailUri !== "") {
      service.play(service.detailUri)
      return true
    }
    if (cursorIndex < 0 || cursorIndex >= activeListItems.length) return false
    activateItem(activeListItems[cursorIndex])
    return true
  }

  function queueCursorItem() {
    if (!service || cursorIndex < 0 || cursorIndex >= activeListItems.length) return
    var item = activeListItems[cursorIndex]
    if (item && item.uri && String(item.uri).indexOf("spotify:track:") === 0) {
      service.addToQueue(item.uri)
    }
  }

  Timer {
    id: searchDebounce
    interval: 300
    repeat: false
    onTriggered: {
      if (root.service && root.webAuthed) {
        root.service.searchSpotify(searchInput.text, root.searchTypeFilter, false)
      }
    }
  }

  // Top tab bar
  Item {
    width: parent.width
    height: tabBar.implicitHeight

    ButtonGroup {
      id: tabBar
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      foreground: root.foreground
      accent: Commons.Color.accent
      fontFamily: root.fontFamily
      fontSize: Style.font.caption
      focusable: false
      value: root.activeTab
      options: [
        { value: "playlists", label: root.strings ? root.strings.t("tabs.playlists") : "Playlists" },
        { value: "search", label: root.strings ? root.strings.t("tabs.search") : "Search" },
        { value: "library", label: root.strings ? root.strings.t("tabs.library") : "Library" },
        { value: "queue", label: root.strings ? root.strings.t("tabs.queue") : "Queue" }
      ]
      onChanged: function(val) { root.selectTab(val) }
    }
  }

  // Web API error banner
  PlainText {
    width: parent.width
    visible: !!(root.service && root.service.webError !== "" && root.activeTab !== "queue")
    wrapMode: Text.WordWrap
    text: root.service ? root.service.webError : ""
    color: bar ? bar.urgent : Commons.Color.urgent
    font.family: root.fontFamily
    font.pixelSize: Style.font.caption
  }

  // Queue tab (works even without Spotify Web API login)
  QueueView {
    width: parent.width
    visible: root.activeTab === "queue"
    bar: root.bar
    service: root.service
    strings: root.strings
    cursorIndex: root.activeTab === "queue" ? root.cursorIndex : -1
    onCursorSelected: function(idx) { root.cursorIndex = idx }
  }

  // Spotify Web API login card when not authenticated
  WebAuthCard {
    id: authCard
    width: parent.width
    visible: root.activeTab !== "queue" && !root.webAuthed
    bar: root.bar
    service: root.service
    strings: root.strings
    onFocusPanelRequested: root.focusPanelRequested()
  }

  // Drill-down detail view (Playlist / Artist / Album)
  Column {
    width: parent.width
    visible: root.activeTab !== "queue" && root.webAuthed && root.inDetail
    spacing: Style.space(6)

    Item {
      width: parent.width
      height: Math.max(backBtn.implicitHeight, playAllBtn.implicitHeight)

      Button {
        id: backBtn
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        iconText: "󰁍"
        tooltipText: root.strings ? root.strings.t("browse.back") : "Back"
        foreground: root.foreground
        horizontalPadding: Style.space(6)
        verticalPadding: Style.space(3)
        onClicked: {
          root.cursorIndex = -1
          if (root.service) root.service.closeDetail()
        }
      }

      PlainText {
        anchors.left: backBtn.right
        anchors.right: playAllBtn.left
        anchors.leftMargin: Style.space(8)
        anchors.rightMargin: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        text: root.service ? root.service.detailTitle : ""
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
        font.bold: true
        elide: Text.ElideRight
      }

      Button {
        id: playAllBtn
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        visible: !!(root.service && root.service.detailUri !== "")
        iconText: "󰐊"
        text: root.strings ? root.strings.t("browse.playAll") : "Play"
        bordered: true
        foreground: root.foreground
        fontFamily: root.fontFamily
        fontSize: Style.font.caption
        horizontalPadding: Style.space(8)
        verticalPadding: Style.space(3)
        onClicked: if (root.service) root.service.play(root.service.detailUri)
      }
    }

    PlainText {
      width: parent.width
      visible: !!(root.service && root.service.detailLoading && root.service.detailItems.length === 0)
      text: root.strings ? root.strings.t("browse.loading") : "Loading..."
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(12)
      bottomPadding: Style.space(12)
    }

    BorderSurface {
      width: parent.width
      visible: !!(root.service && root.service.detailRestricted)
      implicitHeight: restrictedCol.implicitHeight + Style.space(20)
      radius: Style.spacing.labelGap
      color: Style.normalFillFor(root.foreground, Commons.Color.accent)
      borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

      Column {
        id: restrictedCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: Style.space(10)
        spacing: Style.space(10)

        PlainText {
          width: parent.width
          wrapMode: Text.WordWrap
          text: root.strings ? root.strings.t("browse.playlistRestricted") : ""
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
        }

        Button {
          anchors.horizontalCenter: parent.horizontalCenter
          visible: !!(root.service && root.service.detailUri !== "")
          iconText: "󰐊"
          text: root.strings ? root.strings.t("browse.playPlaylistNow") : "Play playlist"
          bordered: true
          foreground: root.foreground
          fontFamily: root.fontFamily
          fontSize: Style.font.bodySmall
          horizontalPadding: Style.space(12)
          verticalPadding: Style.space(5)
          onClicked: if (root.service && root.service.detailUri !== "") root.service.play(root.service.detailUri)
        }
      }
    }

    ListView {
      id: detailList
      visible: !!(root.service && root.service.detailItems.length > 0)
      width: parent.width
      height: Math.min(contentHeight, Style.space(220))
      clip: true
      spacing: Style.space(2)
      model: root.service ? root.service.detailItems : []

      delegate: TrackRow {
        required property var modelData
        required property int index

        width: detailList.width
        bar: root.bar
        showArt: true
        artUrl: modelData && modelData.artUrl ? String(modelData.artUrl) : ""
        title: modelData && modelData.title ? String(modelData.title) : ""
        subtitle: modelData && modelData.artist ? String(modelData.artist) : ""
        durationMs: modelData && modelData.durationMs ? Number(modelData.durationMs) : 0
        playing: root.isCurrentTrack(modelData)
        playbackActive: !!(root.service && root.service.isPlaying)
        hasCursor: root.inDetail && root.cursorIndex === index
        queued: !!(root.service && modelData && modelData.uri && String(modelData.uri) === root.service.lastQueuedUri)
        showQueueButton: true
        queueTooltip: root.strings ? root.strings.t("queue.addToQueue") : "Add to queue"

        onRowHovered: function(h) { if (h) root.cursorIndex = index }
        onActivated: if (root.service && modelData && modelData.uri) root.service.play(String(modelData.uri))
        onQueueRequested: if (root.service && modelData && modelData.uri) root.service.addToQueue(String(modelData.uri))
      }
    }

    // Artist albums section
    PanelSectionHeader {
      visible: !!(root.service && root.service.detailKind === "artist" && root.service.detailAlbums.length > 0)
      foreground: root.foreground
      fontFamily: root.fontFamily
      text: root.strings ? root.strings.t("browse.albumsSection") : "Albums"
    }

    ListView {
      id: artistAlbumsList
      visible: !!(root.service && root.service.detailKind === "artist" && root.service.detailAlbums.length > 0)
      width: parent.width
      height: Math.min(contentHeight, Style.space(120))
      clip: true
      spacing: Style.space(2)
      model: root.service ? root.service.detailAlbums : []

      delegate: TrackRow {
        required property var modelData
        required property int index
        readonly property int combinedIdx: (root.service && root.service.detailItems ? root.service.detailItems.length : 0) + index
        width: artistAlbumsList.width
        bar: root.bar
        showArt: true
        artUrl: modelData && modelData.artUrl ? String(modelData.artUrl) : ""
        fallbackIcon: "󰀥"
        title: modelData && modelData.title ? String(modelData.title) : ""
        subtitle: modelData && modelData.releaseDate ? String(modelData.releaseDate) : ""
        playing: root.isCurrentContext(modelData)
        playbackActive: !!(root.service && root.service.isPlaying)
        hasCursor: root.inDetail && root.cursorIndex === combinedIdx
        onRowHovered: function(h) { if (h) root.cursorIndex = combinedIdx }
        onActivated: if (root.service && modelData) root.service.openAlbum(modelData.id, modelData.title, modelData.uri, false)
      }
    }

    Button {
      anchors.horizontalCenter: parent.horizontalCenter
      visible: !!(root.service && root.service.detailHasMore && !root.service.detailLoading)
      text: root.strings ? root.strings.t("browse.loadMore") : "Load more"
      foreground: root.foreground
      fontFamily: root.fontFamily
      fontSize: Style.font.caption
      onClicked: {
        if (!root.service) return
        if (root.service.detailKind === "playlist") root.service.openPlaylist(root.service.detailId, root.service.detailTitle, root.service.detailUri, true)
        else if (root.service.detailKind === "album") root.service.openAlbum(root.service.detailId, root.service.detailTitle, root.service.detailUri, true)
      }
    }
  }

  // Playlists tab
  Column {
    width: parent.width
    visible: root.activeTab === "playlists" && root.webAuthed && !root.inDetail
    spacing: Style.space(6)

    Connections {
      target: root.service
      function onPinPendingChanged() {
        if (root.service && !root.service.pinPending && root.service.pinError === "" && root.showPinForm) {
          pinUrlInput.text = ""
          pinNameInput.text = ""
          pinUrlInput.focus = false
          pinNameInput.focus = false
          root.showPinForm = false
          root.focusPanelRequested()
        }
      }
    }

    Item {
      width: parent.width
      height: pinToggleBtn.implicitHeight

      Button {
        id: pinToggleBtn
        anchors.right: parent.right
        iconText: "󰐃"
        text: root.strings ? root.strings.t("browse.pinPlaylist") : "Pin playlist"
        selected: root.showPinForm
        foreground: root.foreground
        fontFamily: root.fontFamily
        fontSize: Style.font.caption
        horizontalPadding: Style.space(6)
        verticalPadding: Style.space(2)
        onClicked: {
          root.showPinForm = !root.showPinForm
          if (root.showPinForm) {
            if (root.service) root.service.pinError = ""
            Qt.callLater(function() { pinUrlInput.forceActiveFocus() })
          }
        }
      }
    }

    BorderSurface {
      width: parent.width
      visible: root.showPinForm
      implicitHeight: pinFormCol.implicitHeight + Style.space(16)
      radius: Style.spacing.labelGap
      color: Style.normalFillFor(root.foreground, Commons.Color.accent)
      borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

      Column {
        id: pinFormCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: Style.space(8)
        spacing: Style.space(6)

        TextField {
          id: pinUrlInput
          width: parent.width
          foreground: root.foreground
          accent: Commons.Color.accent
          font.family: root.fontFamily
          placeholderText: root.strings ? root.strings.t("browse.pinUrlPlaceholder") : "Spotify playlist link or URI..."
          onAccepted: if (root.service && text.trim() !== "") root.service.pinPlaylist(text, pinNameInput.text)
          Keys.onEscapePressed: {
            focus = false
            root.showPinForm = false
            root.focusPanelRequested()
          }
        }

        TextField {
          id: pinNameInput
          width: parent.width
          foreground: root.foreground
          accent: Commons.Color.accent
          font.family: root.fontFamily
          placeholderText: root.strings ? root.strings.t("browse.pinNamePlaceholder") : "Name (optional)"
          onAccepted: if (root.service && pinUrlInput.text.trim() !== "") root.service.pinPlaylist(pinUrlInput.text, text)
          Keys.onEscapePressed: {
            focus = false
            root.showPinForm = false
            root.focusPanelRequested()
          }
        }

        PlainText {
          width: parent.width
          visible: !!(root.service && root.service.pinError !== "")
          wrapMode: Text.WordWrap
          text: root.service ? String(root.service.pinError || "") : ""
          color: root.bar ? root.bar.urgent : Commons.Color.urgent
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
        }

        Row {
          anchors.right: parent.right
          spacing: Style.space(6)

          Button {
            text: root.strings ? root.strings.t("web.cancel") : "Cancel"
            foreground: root.foreground
            fontFamily: root.fontFamily
            fontSize: Style.font.caption
            horizontalPadding: Style.space(8)
            verticalPadding: Style.space(3)
            onClicked: {
              pinUrlInput.focus = false
              pinNameInput.focus = false
              root.showPinForm = false
              root.focusPanelRequested()
            }
          }

          Button {
            text: root.strings ? root.strings.t("browse.pinAdd") : "Pin"
            iconText: "󰐃"
            bordered: true
            enabled: !!(root.service && !root.service.pinPending && pinUrlInput.text.trim() !== "")
            opacity: enabled ? 1.0 : 0.45
            foreground: root.foreground
            fontFamily: root.fontFamily
            fontSize: Style.font.caption
            horizontalPadding: Style.space(8)
            verticalPadding: Style.space(3)
            onClicked: if (root.service) root.service.pinPlaylist(pinUrlInput.text, pinNameInput.text)
          }
        }
      }
    }

    PlainText {
      width: parent.width
      visible: !!(root.service && root.service.playlistsLoading && root.service.displayPlaylists.length === 0)
      text: root.strings ? root.strings.t("browse.loading") : "Loading..."
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(12)
      bottomPadding: Style.space(12)
    }

    PlainText {
      width: parent.width
      visible: !!(root.service && !root.service.playlistsLoading && root.service.displayPlaylists.length === 0)
      text: root.strings ? root.strings.t("browse.playlistsEmpty") : "No playlists found"
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(12)
      bottomPadding: Style.space(12)
    }

    ListView {
      id: playlistsList
      visible: !!(root.service && root.service.displayPlaylists.length > 0)
      width: parent.width
      height: Math.min(contentHeight, Style.space(260))
      clip: true
      spacing: Style.space(2)
      model: root.service ? root.service.displayPlaylists : []

      delegate: TrackRow {
        required property var modelData
        required property int index

        width: playlistsList.width
        bar: root.bar
        showArt: true
        artUrl: modelData && modelData.artUrl ? String(modelData.artUrl) : ""
        fallbackIcon: modelData && modelData.isLiked ? "󰋑" : (modelData && modelData.isPinned ? "󰐃" : "󰲸")
        actionIcon: "󰐊"
        title: modelData && modelData.isLiked
          ? (root.strings ? root.strings.t("browse.likedSongs") : "Liked Songs")
          : (modelData && modelData.title ? String(modelData.title) : "")
        subtitle: {
          if (!modelData) return ""
          var count = Number(modelData.itemCount) || 0
          if (modelData.isPinned && count === 0 && !modelData.owner) {
            return root.strings ? root.strings.t("browse.pinnedLabel") : "Pinned"
          }
          if (count === 0 && modelData.owner) return String(modelData.owner)
          var countStr = root.strings
            ? root.strings.tn("browse.tracksCount", count).arg(Commons.I18n.formatNumber(count, 0))
            : (count + " tracks")
          return modelData.owner ? (modelData.owner + " · " + countStr) : countStr
        }
        hasCursor: root.activeTab === "playlists" && !root.inDetail && root.cursorIndex === index
        playing: root.isCurrentContext(modelData)
        playbackActive: !!(root.service && root.service.isPlaying)
        showQueueButton: !!(modelData && modelData.uri && String(modelData.uri) !== "")
        queueTooltip: root.strings ? root.strings.t("browse.playAll") : "Play"
        showSecondaryButton: !!(modelData && modelData.isPinned)
        secondaryIcon: "󰅖"
        secondaryTooltip: root.strings ? root.strings.t("browse.unpinPlaylist") : "Unpin playlist"

        onRowHovered: function(h) { if (h) root.cursorIndex = index }
        onActivated: root.activateItem(modelData)
        onQueueRequested: if (root.service && modelData && modelData.uri) root.service.play(String(modelData.uri))
        onSecondaryRequested: if (root.service && modelData && modelData.id) root.service.unpinPlaylist(String(modelData.id))
      }
    }

    Button {
      anchors.horizontalCenter: parent.horizontalCenter
      visible: !!(root.service && root.service.playlistsHasMore && !root.service.playlistsLoading)
      text: root.strings ? root.strings.t("browse.loadMore") : "Load more"
      foreground: root.foreground
      fontFamily: root.fontFamily
      fontSize: Style.font.caption
      onClicked: if (root.service) root.service.fetchPlaylists(true)
    }
  }

  // Search tab
  Column {
    width: parent.width
    visible: root.activeTab === "search" && root.webAuthed && !root.inDetail
    spacing: Style.space(6)

    TextField {
      id: searchInput
      width: parent.width
      foreground: root.foreground
      accent: Commons.Color.accent
      font.family: root.fontFamily
      placeholderText: root.strings ? root.strings.t("browse.searchPlaceholder") : "Search..."
      onTextChanged: searchDebounce.restart()
      onAccepted: {
        searchDebounce.stop()
        if (root.service && root.webAuthed) root.service.searchSpotify(text, root.searchTypeFilter, false)
        focus = false
        root.focusPanelRequested()
      }
      Keys.onEscapePressed: {
        focus = false
        root.focusPanelRequested()
      }
    }

    ButtonGroup {
      foreground: root.foreground
      accent: Commons.Color.accent
      fontFamily: root.fontFamily
      fontSize: Style.font.caption
      focusable: false
      value: root.searchTypeFilter
      options: [
        { value: "all", label: root.strings ? root.strings.t("browse.filterAll") : "All" },
        { value: "track", label: root.strings ? root.strings.t("browse.filterTracks") : "Tracks" },
        { value: "artist", label: root.strings ? root.strings.t("browse.filterArtists") : "Artists" },
        { value: "album", label: root.strings ? root.strings.t("browse.filterAlbums") : "Albums" },
        { value: "playlist", label: root.strings ? root.strings.t("browse.filterPlaylists") : "Playlists" }
      ]
      onChanged: function(val) {
        root.searchTypeFilter = val
        root.cursorIndex = -1
        if (root.service && root.webAuthed && searchInput.text.trim() !== "") {
          root.service.searchSpotify(searchInput.text, val, false)
        }
      }
    }

    PlainText {
      width: parent.width
      visible: !!(root.service && root.service.searchLoading && root.visibleSearchItems.length === 0)
      text: root.strings ? root.strings.t("browse.loading") : "Loading..."
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(10)
      bottomPadding: Style.space(10)
    }

    PlainText {
      width: parent.width
      visible: !!(root.service && !root.service.searchLoading && root.visibleSearchItems.length === 0)
      text: searchInput.text.trim() === ""
        ? (root.strings ? root.strings.t("browse.searchPrompt") : "Type to search Spotify")
        : (root.strings ? root.strings.t("browse.noResults") : "No results")
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(10)
      bottomPadding: Style.space(10)
    }

    ListView {
      id: searchList
      visible: root.visibleSearchItems.length > 0
      width: parent.width
      height: Math.min(contentHeight, Style.space(220))
      clip: true
      spacing: Style.space(2)
      model: root.visibleSearchItems

      delegate: TrackRow {
        required property var modelData
        required property int index

        readonly property bool isTrack: !!(modelData && modelData.kind === "track")
        width: searchList.width
        bar: root.bar
        showArt: true
        artUrl: modelData && modelData.artUrl ? String(modelData.artUrl) : ""
        fallbackIcon: {
          var k = modelData ? String(modelData.kind || "") : ""
          if (k === "playlist") return "󰲸"
          if (k === "artist") return "󰠃"
          if (k === "album") return "󰀥"
          return "󰝚"
        }
        title: modelData && modelData.title ? String(modelData.title) : ""
        subtitle: {
          if (!modelData) return ""
          if (isTrack) return modelData.artist || ""
          var tag = String(modelData.kind || "").toUpperCase()
          return modelData.subtitle ? (tag + " · " + modelData.subtitle) : tag
        }
        durationMs: isTrack && modelData.durationMs ? Number(modelData.durationMs) : 0
        playing: isTrack ? root.isCurrentTrack(modelData) : root.isCurrentContext(modelData)
        playbackActive: !!(root.service && root.service.isPlaying)
        hasCursor: root.activeTab === "search" && !root.inDetail && root.cursorIndex === index
        queued: isTrack && !!(root.service && modelData && modelData.uri && String(modelData.uri) === root.service.lastQueuedUri)
        showQueueButton: isTrack
        queueTooltip: root.strings ? root.strings.t("queue.addToQueue") : "Add to queue"

        onRowHovered: function(h) { if (h) root.cursorIndex = index }
        onActivated: root.activateItem(modelData)
        onQueueRequested: if (root.service && modelData && modelData.uri) root.service.addToQueue(String(modelData.uri))
      }
    }

    Button {
      anchors.horizontalCenter: parent.horizontalCenter
      visible: !!(root.service && root.service.searchHasMore && !root.service.searchLoading && root.visibleSearchItems.length > 0)
      text: root.strings ? root.strings.t("browse.loadMore") : "Load more"
      foreground: root.foreground
      fontFamily: root.fontFamily
      fontSize: Style.font.caption
      onClicked: if (root.service) root.service.searchSpotify(searchInput.text, root.searchTypeFilter, true)
    }
  }

  // Library tab
  Column {
    width: parent.width
    visible: root.activeTab === "library" && root.webAuthed && !root.inDetail
    spacing: Style.space(6)

    ButtonGroup {
      foreground: root.foreground
      accent: Commons.Color.accent
      fontFamily: root.fontFamily
      fontSize: Style.font.caption
      focusable: false
      value: root.service ? root.service.libraryKind : "liked"
      options: [
        { value: "liked", label: root.strings ? root.strings.t("browse.liked") : "Liked" },
        { value: "recent", label: root.strings ? root.strings.t("browse.recent") : "Recent" },
        { value: "albums", label: root.strings ? root.strings.t("browse.albums") : "Albums" },
        { value: "artists", label: root.strings ? root.strings.t("browse.artists") : "Artists" }
      ]
      onChanged: function(val) {
        root.cursorIndex = -1
        if (root.service) root.service.fetchLibrary(val, false)
      }
    }

    PlainText {
      width: parent.width
      visible: !!(root.service && root.service.libraryLoading && root.service.libraryItems.length === 0)
      text: root.strings ? root.strings.t("browse.loading") : "Loading..."
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(12)
      bottomPadding: Style.space(12)
    }

    PlainText {
      width: parent.width
      visible: !!(root.service && !root.service.libraryLoading && root.service.libraryItems.length === 0)
      text: root.strings ? root.strings.t("browse.libraryEmpty") : "Nothing here yet"
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(12)
      bottomPadding: Style.space(12)
    }

    ListView {
      id: libraryList
      visible: !!(root.service && root.service.libraryItems.length > 0)
      width: parent.width
      height: Math.min(contentHeight, Style.space(220))
      clip: true
      spacing: Style.space(2)
      model: root.service ? root.service.libraryItems : []

      delegate: TrackRow {
        required property var modelData
        required property int index

        readonly property bool isTrack: !!(modelData && modelData.kind === "track")
        width: libraryList.width
        bar: root.bar
        showArt: true
        artUrl: modelData && modelData.artUrl ? String(modelData.artUrl) : ""
        fallbackIcon: {
          var k = modelData ? String(modelData.kind || "") : ""
          if (k === "artist") return "󰠃"
          if (k === "album") return "󰀥"
          return "󰝚"
        }
        title: modelData && modelData.title ? String(modelData.title) : ""
        subtitle: isTrack ? (modelData.artist || "") : (modelData && modelData.subtitle ? String(modelData.subtitle) : "")
        durationMs: isTrack && modelData.durationMs ? Number(modelData.durationMs) : 0
        playing: isTrack ? root.isCurrentTrack(modelData) : root.isCurrentContext(modelData)
        playbackActive: !!(root.service && root.service.isPlaying)
        hasCursor: root.activeTab === "library" && !root.inDetail && root.cursorIndex === index
        queued: isTrack && !!(root.service && modelData && modelData.uri && String(modelData.uri) === root.service.lastQueuedUri)
        showQueueButton: isTrack
        queueTooltip: root.strings ? root.strings.t("queue.addToQueue") : "Add to queue"

        onRowHovered: function(h) { if (h) root.cursorIndex = index }
        onActivated: root.activateItem(modelData)
        onQueueRequested: if (root.service && modelData && modelData.uri) root.service.addToQueue(String(modelData.uri))
      }
    }

    Button {
      anchors.horizontalCenter: parent.horizontalCenter
      visible: !!(root.service && root.service.libraryHasMore && !root.service.libraryLoading)
      text: root.strings ? root.strings.t("browse.loadMore") : "Load more"
      foreground: root.foreground
      fontFamily: root.fontFamily
      fontSize: Style.font.caption
      onClicked: if (root.service) root.service.fetchLibrary(root.service.libraryKind, true)
    }
  }
}

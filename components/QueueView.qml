import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons

Column {
  id: root

  property QtObject bar: null
  property var service: null
  property var strings: null
  property int cursorIndex: -1

  signal cursorSelected(int index)

  onCursorIndexChanged: {
    if (cursorIndex >= 0 && cursorIndex < items.length) {
      queueList.positionViewAtIndex(cursorIndex, ListView.Contain)
    }
  }

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property var items: service && Array.isArray(service.queueItems) ? service.queueItems : []

  spacing: Style.space(6)

  Item {
    width: parent.width
    height: Math.max(headerText.implicitHeight, refreshBtn.implicitHeight)

    PanelSectionHeader {
      id: headerText
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      foreground: root.foreground
      fontFamily: root.fontFamily
      text: root.strings
        ? root.strings.tn("queue.upcoming", root.items.length).arg(Commons.I18n.formatNumber(root.items.length, 0))
        : ("Up next · " + root.items.length)
    }

    Button {
      id: refreshBtn
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      iconText: "󰑐"
      tooltipText: root.strings ? root.strings.t("queue.refresh") : "Refresh"
      foreground: root.foreground
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(3)
      onClicked: if (root.service) root.service.refreshQueue()
    }
  }

  PlainText {
    width: parent.width
    visible: root.items.length === 0
    text: root.strings ? root.strings.t("queue.empty") : "Queue is empty"
    color: root.dim
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    horizontalAlignment: Text.AlignHCenter
    topPadding: Style.space(12)
    bottomPadding: Style.space(12)
  }

  ListView {
    id: queueList
    visible: root.items.length > 0
    width: parent.width
    height: Math.min(contentHeight, Style.space(220))
    clip: true
    spacing: Style.space(2)
    model: root.items

    delegate: TrackRow {
      required property var modelData
      required property int index

      width: queueList.width
      bar: root.bar
      showArt: true
      artUrl: modelData && modelData.artUrl ? String(modelData.artUrl) : ""
      title: modelData && modelData.title ? String(modelData.title) : ""
      subtitle: modelData && modelData.artist ? String(modelData.artist) : ""
      durationMs: modelData && modelData.durationMs ? Number(modelData.durationMs) : 0
      hasCursor: root.cursorIndex === index

      onRowHovered: function(h) {
        if (h) root.cursorSelected(index)
      }
      onActivated: {
        if (root.service && modelData && modelData.uri) {
          root.service.play(String(modelData.uri))
        }
      }
    }
  }
}

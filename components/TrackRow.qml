import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "Sanitize.js" as Sanitize

BorderSurface {
  id: root

  property QtObject bar: null
  property string title: ""
  property string subtitle: ""
  property int durationMs: 0
  property string artUrl: ""
  property bool showArt: false
  property string fallbackIcon: "󰝚"
  property string actionIcon: "󰐕"
  property bool selected: false
  property bool playing: false
  property bool playbackActive: false
  property bool hasCursor: false
  property bool queued: false
  property bool showQueueButton: false
  property string queueTooltip: ""
  property bool showSecondaryButton: false
  property string secondaryIcon: "󰅖"
  property string secondaryTooltip: ""

  signal activated()
  signal queueRequested()
  signal secondaryRequested()
  signal rowHovered(bool hovered)

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property bool hot: mouseArea.containsMouse || hasCursor

  height: Math.max(contentRow.implicitHeight, showArt ? artBox.height : 0) + Style.space(10)
  radius: Style.spacing.labelGap
  color: (selected || playing)
    ? Style.selectedFillFor(foreground, Commons.Color.accent)
    : (hot ? Style.hoverFillFor(foreground, Commons.Color.accent) : "transparent")
  borderSpec: selected
    ? Border.controlSpec("normal", foreground, Commons.Color.accent)
    : Border.none()

  Rectangle {
    visible: root.playing
    x: root.borderLeft + Style.space(2)
    y: Style.space(5)
    width: Math.max(2, Style.space(2))
    height: Math.max(8, parent.height - Style.space(10))
    radius: 1
    color: Commons.Color.accent
  }

  Row {
    id: contentRow
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    anchors.leftMargin: root.borderLeft + Style.space(8)
    anchors.rightMargin: root.borderRight + Style.space(8)
    spacing: Style.space(8)

    BorderSurface {
      id: artBox
      visible: root.showArt
      width: Style.space(32)
      height: Style.space(32)
      radius: Style.spacing.labelGap
      anchors.verticalCenter: parent.verticalCenter
      color: Style.normalFillFor(root.foreground, Commons.Color.accent)
      borderSpec: Border.controlSpec("normal", root.foreground, Commons.Color.accent)

      SizedImage {
        anchors.fill: parent
        anchors.margins: Style.space(1)
        crop: true
        url: root.artUrl
        visible: url !== ""
      }

      PlainText {
        anchors.centerIn: parent
        visible: root.artUrl === ""
        text: root.fallbackIcon
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
      }
    }

    Column {
      width: Math.max(
        40,
        parent.width
          - (artBox.visible ? artBox.width + Style.space(8) : 0)
          - (playingGlyph.visible ? playingGlyph.implicitWidth + Style.space(8) : 0)
          - (durationLabel.visible ? durationLabel.implicitWidth + Style.space(8) : 0)
          - (secondaryBtn.visible ? secondaryBtn.implicitWidth + Style.space(8) : 0)
          - (queueBtn.visible ? queueBtn.implicitWidth + Style.space(8) : 0)
      )
      spacing: Style.space(1)
      anchors.verticalCenter: parent.verticalCenter

      PlainText {
        width: parent.width
        text: root.title
        color: root.playing ? Commons.Color.accent : root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.bodySmall
        font.bold: root.selected || root.playing
        elide: Text.ElideRight
      }

      PlainText {
        width: parent.width
        text: root.subtitle
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
        visible: text !== ""
      }
    }

    PlainText {
      id: playingGlyph
      anchors.verticalCenter: parent.verticalCenter
      visible: root.playing
      text: root.playbackActive ? "󰕾" : "󰏤"
      color: Commons.Color.accent
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
    }

    PlainText {
      id: durationLabel
      anchors.verticalCenter: parent.verticalCenter
      visible: root.durationMs > 0
      text: Sanitize.formatDuration(root.durationMs)
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
    }

    Button {
      id: secondaryBtn
      visible: root.showSecondaryButton
      anchors.verticalCenter: parent.verticalCenter
      iconText: root.secondaryIcon
      tooltipText: root.secondaryTooltip
      foreground: root.foreground
      horizontalPadding: Style.space(4)
      verticalPadding: Style.space(2)
      onClicked: root.secondaryRequested()
    }

    Button {
      id: queueBtn
      visible: root.showQueueButton
      anchors.verticalCenter: parent.verticalCenter
      iconText: root.queued ? "󰄬" : root.actionIcon
      selected: root.queued
      tooltipText: root.queueTooltip
      foreground: root.queued ? Commons.Color.accent : root.foreground
      horizontalPadding: Style.space(4)
      verticalPadding: Style.space(2)
      onClicked: root.queueRequested()
    }
  }

  MouseArea {
    id: mouseArea
    anchors.fill: parent
    anchors.rightMargin: (queueBtn.visible ? queueBtn.width + Style.space(8) : 0)
      + (secondaryBtn.visible ? secondaryBtn.width + Style.space(8) : 0)
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    onEntered: root.rowHovered(true)
    onExited: root.rowHovered(false)
    onClicked: root.activated()
  }
}

import QtQuick
import qs.Commons
import qs.Commons as Commons

// Enforces Text.PlainText on all plugin-owned text so untrusted track, artist,
// album, or device names can never be interpreted as QML rich text.
Text {
  textFormat: Text.PlainText
  font.family: Style.font.family
  color: Commons.Color.foreground
}

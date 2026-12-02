.pragma library

// Neutralizes markup-shaped input before passing dynamic strings to
// Omarchy-owned sinks (such as shared tooltips) whose internal Text format
// the plugin cannot control.
function plainText(value, maxLen) {
  var s = String(value === undefined || value === null ? "" : value)
  s = s.replace(/[\u0000-\u001F\u007F]/g, " ")
  s = s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  s = s.replace(/\s+/g, " ").trim()
  var limit = (typeof maxLen === "number" && maxLen > 0) ? Math.floor(maxLen) : 240
  if (s.length > limit) s = s.slice(0, Math.max(1, limit - 1)) + "…"
  return s
}

// Strips control characters and clips length without HTML-escaping,
// for plugin-owned PlainText elements (which already enforce Text.PlainText).
function clipText(value, maxLen) {
  var s = String(value === undefined || value === null ? "" : value)
  s = s.replace(/[\u0000-\u001F\u007F]/g, " ")
  s = s.replace(/\s+/g, " ").trim()
  var limit = (typeof maxLen === "number" && maxLen > 0) ? Math.floor(maxLen) : 240
  if (s.length > limit) s = s.slice(0, Math.max(1, limit - 1)) + "…"
  return s
}

function formatDuration(ms) {
  var totalSeconds = Math.max(0, Math.floor((Number(ms) || 0) / 1000))
  var hours = Math.floor(totalSeconds / 3600)
  var minutes = Math.floor((totalSeconds % 3600) / 60)
  var seconds = totalSeconds % 60
  var secStr = seconds < 10 ? ("0" + seconds) : String(seconds)
  if (hours > 0) {
    var minStr = minutes < 10 ? ("0" + minutes) : String(minutes)
    return hours + ":" + minStr + ":" + secStr
  }
  return minutes + ":" + secStr
}

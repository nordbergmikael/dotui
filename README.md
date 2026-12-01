# SpotUI (`nordbergmikael.spotui`)

Native **Omarchy shell** plugin for Spotify playback control via local [Spotify Soloist](https://developer.spotify.com/documentation/soloist/reference) WebSocket (with Spotify Web API browsing/search in Stage 2).

## Prerequisites

1. Install and configure local `soloist`:
   ```bash
   soloist setup-api-key
   ```
2. Run Soloist locally with WebSocket enabled on loopback:
   ```bash
   soloist --device-name "Omarchy" --ws 127.0.0.1:0
   ```
   Or install the included systemd user service:
   ```bash
   mkdir -p ~/.config/systemd/user
   cp systemd/soloist.service ~/.config/systemd/user/soloist.service
   systemctl --user daemon-reload
   systemctl --user enable --now soloist.service
   ```
3. Pair once by selecting your Soloist device under **Spotify Connect** in the Spotify app.

## Installation

### From Git (recommended)

```bash
omarchy plugin add https://github.com/nordbergmikael/spotui.git --enable
```

### Local development install

```bash
./scripts/install-dev.sh
omarchy plugin enable nordbergmikael.spotui --section right
```

## Bar Interactions

| Action | Behavior |
|---|---|
| Left click | Open / close SpotUI panel |
| Right click | Play / pause |
| Middle click | Next track |
| Scroll wheel | Adjust Soloist volume (`±volumeStep`) |

## Keyboard Shortcuts (inside panel)

| Key | Action |
|---|---|
| `Esc` | Close panel |
| `Space` | Play / pause |
| `↑` / `↓` or `k` / `j` | Move selection in queue |
| `Enter` | Play selected queue item |
| `n` / `p` | Next / previous track |
| `s` | Toggle shuffle |
| `r` | Cycle repeat (`off` → `context` → `track`) |
| `+` / `-` | Volume up / down |

## IPC & Hyprland Keybindings

SpotUI exposes `ShellIpc` on `nordbergmikael.spotui`:

```bash
omarchy-shell nordbergmikael.spotui toggle
omarchy-shell nordbergmikael.spotui playPause
omarchy-shell nordbergmikael.spotui next
omarchy-shell nordbergmikael.spotui prev
```

Example binding for `~/.config/hypr/bindings.lua`:

```lua
o.bind("SUPER SHIFT, M", "exec, omarchy-shell nordbergmikael.spotui toggle")
```

## Configuration (`~/.config/omarchy/shell.json`)

```json
{
  "id": "nordbergmikael.spotui",
  "soloistDataDir": "",
  "wsEndpoint": "",
  "volumeStep": 5
}
```

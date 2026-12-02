# DotUI (`nordbergmikael.dotui`)

Native **Omarchy shell** plugin for Spotify playback control and library browsing:

- **100% local playback control** over [Spotify Soloist](https://developer.spotify.com/documentation/soloist/reference) WebSocket (`127.0.0.1`) — instant play/pause, seek, volume, shuffle, repeat, queue, and device activation with zero cloud polling.
- **Read-only Spotify Web API (OAuth 2.0 PKCE)** for browsing your playlists, searching tracks/artists/albums/playlists, and exploring Liked Songs, Recently Played, Saved Albums, and Followed Artists.
- **Native Omarchy design** — built with `qs.Ui` / `qs.Commons`, follows Omarchy themes and Hyprland corner rounding live, supports horizontal and vertical bars, and ships live `en` / `sv` translations via `Commons.Translations`.
- **Zero external Python dependencies** — runs on Python 3 stdlib out of the box.

## 1. Set up Spotify Soloist (local playback)

1. Configure your Soloist API key once:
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
4. **Lossless audio (optional):** Soloist supports up to 24-bit/44.1 kHz FLAC. Select your Soloist device in Spotify Connect → device audio quality settings in the official Spotify app and choose **Lossless**.

## 2. Set up Spotify Web API (Playlists, Search & Library)

1. Open the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) and create an app (e.g. `DotUI`).
2. Add the loopback Redirect URI:
   ```text
   http://127.0.0.1:8888/callback
   ```
3. Copy your **Client ID** (no Client Secret is needed — DotUI uses PKCE).
4. Open the DotUI panel, paste your Client ID, and click **Sign in with Spotify**.

> **Note:** In Spotify's 2026 Development Mode, track lists for playlists you don't own or collaborate on are restricted by the Web API — DotUI still lets you play any playlist directly via Soloist.

## 3. Install DotUI

### From Git (recommended)

```bash
omarchy plugin add https://github.com/nordbergmikael/dotui.git --enable
```

On first playback, DotUI automatically compiles its lightweight C PipeWire visualizer into `~/.cache/dotui/dotui-meter` (and recompiles automatically after plugin updates). If `gcc` or `libpipewire-0.3` headers are not installed, it falls back seamlessly to Python/`pw-cat`.

### Local development install

```bash
./scripts/install-dev.sh --restart
omarchy plugin enable nordbergmikael.dotui --section right
```

## Bar Interactions

| Action | Behavior |
|---|---|
| Left click | Open / close DotUI panel |
| Right click | Play / pause |
| Middle click | Next track |
| Scroll wheel | Adjust Soloist volume (`±volumeStep`) |

## Keyboard Shortcuts (inside panel)

| Key | Action |
|---|---|
| `?` | Toggle keyboard shortcuts help |
| `Esc` | Close help → unfocus input → exit drill-down → close panel |
| `Space` | Play / pause |
| `↑` / `↓` or `k` / `j` | Move selection (auto-scrolls list) |
| `←` / `→` or `h` / `l` | Switch filter / sub-tab, or step back / open drill-down |
| `Tab` / `Shift+Tab` | Switch tabs (`Playlists` · `Search` · `Library` · `Queue`) |
| `/` | Jump to Search and focus search input |
| `Enter` | Play track or open playlist / artist / album |
| `q` | Add highlighted track to Soloist queue |
| `n` / `p` | Next / previous track |
| `s` | Toggle shuffle |
| `r` | Cycle repeat (`off` → `context` → `track`) |
| `v` | Toggle spectrum visualizer (`Bars` / `Off`) |
| `a` | Activate Soloist as the active Connect device |
| `+` / `-` | Volume up / down |

## IPC & Hyprland Keybindings

DotUI exposes `ShellIpc` on `nordbergmikael.dotui`:

```bash
omarchy-shell nordbergmikael.dotui toggle
omarchy-shell nordbergmikael.dotui playPause
omarchy-shell nordbergmikael.dotui next
omarchy-shell nordbergmikael.dotui prev
```

Example binding for `~/.config/hypr/bindings.lua`:

```lua
o.bind("SUPER SHIFT, M", "exec, omarchy-shell nordbergmikael.dotui toggle")
```

## Configuration & Storage

Optional overrides in `~/.config/omarchy/shell.json`:

```json
{
  "id": "nordbergmikael.dotui",
  "soloistDataDir": "",
  "wsEndpoint": "",
  "clientId": "",
  "redirectPort": 8888,
  "volumeStep": 5
}
```

- Client ID config: `~/.config/dotui/config.json` (`0600`)
- OAuth tokens: `~/.local/state/dotui/tokens.json` (`0600`, never stored in `shell.json`)

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
omarchy plugin validate .
```

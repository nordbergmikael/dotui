# DotUI (`io.github.nordbergmikael.dotui`)

A native **Omarchy shell** plugin for Spotify playback control, library browsing, and real-time PipeWire audio visualization — built for speed, low CPU usage, and keyboard-first control.

![DotUI preview](preview.png)

## Features

- **100% local playback control** over [Spotify Soloist](https://developer.spotify.com/documentation/soloist/reference) loopback WebSocket (`127.0.0.1`) — instant play/pause, seek, volume, shuffle, repeat, queue, device activation, optional **pause on screen lock**, and automatic **90-day Soloist build expiry warnings** with zero cloud polling.
- **Spotify Web API (OAuth 2.0 PKCE)** — browse your **Playlists** (with **Liked Songs** pinned at the top), **Search** (Tracks, Artists, Albums, Playlists), and **Library** (Liked, Recently Played, Saved Albums, Followed Artists), save/remove tracks with the **Heart** (`♥` / `f`) button, and get full drill-down views with subtle active track/playlist highlighting.
- **In-panel Settings (`󰒓`)** — toggle spectrum bars, bar mini-EQ, bar track peek, ambient cover glow, PipeWire audio format pill, scroll volume step, and pause on screen lock directly inside the panel, plus live Soloist build expiry status and Web API connection controls.
- **Local Pinned Playlists** — paste any Spotify playlist link, URI, or ID (including followed playlists or Spotify editorial/algorithmic mixes like *Discover Weekly* and *Daily Mix*) to pin it at the top of your Playlists tab and play it directly through Soloist.
- **Click-to-search artist** — click the artist name next to the album art in *Now Playing* to jump directly to **Search → Artists** for that artist.
- **Real-time PipeWire audio visualizer** — 20-band seekable spectrum bars, 4-bar topbar mini-EQ, subtle ambient album-art glow, and live PipeWire sample rate/format pill. Auto-compiles a tiny native C binary (`~1%` total CPU, `0%` when paused or disabled) with automatic Python/`pw-cat` fallback.
- **Native Omarchy design** — follows Omarchy themes and Hyprland corner rounding live, works on both horizontal and vertical bars, supports English (`en`) and Swedish (`sv`) translations, and requires **zero external Python packages** (Python 3 stdlib only).

---

## Requirements

- [Omarchy](https://omarchy.org) shell (`omarchy-shell`)
- Spotify Premium account + [Spotify Soloist](https://developer.spotify.com/documentation/soloist/reference)
- Python 3 (standard library only)
- PipeWire (for the optional real-time audio visualizer)
- *Optional:* `gcc` (or `cc`), `pkg-config`, and PipeWire development headers (`libpipewire-0.3`) — used once to auto-compile the native C visualizer; falls back automatically to Python/`pw-cat` if unavailable.
- No `sudo` or `pkexec` is required.

---

## Installation

### From Git (recommended)

```bash
omarchy plugin add https://github.com/nordbergmikael/dotui.git --enable
```

That's it — no manual build step is required. On first playback, DotUI automatically compiles its lightweight C PipeWire visualizer into `~/.cache/dotui/dotui-meter` (and automatically recompiles it whenever the plugin updates).

### Local development install

```bash
./scripts/install-dev.sh --restart
omarchy plugin enable io.github.nordbergmikael.dotui --section right
```

---

## Setup

### 1. Set up Spotify Soloist (Local Playback)

DotUI connects automatically to a local Soloist instance on `127.0.0.1` by reading `~/.local/share/soloist/ws.addr` and `ws.port`.

1. Configure your Soloist API key once:
   ```bash
   soloist setup-api-key
   ```
2. Start Soloist with its local loopback WebSocket enabled:
   ```bash
   soloist --device-name "Omarchy" --ws 127.0.0.1:0
   ```
   Or install the included systemd user service so Soloist starts automatically on login (use `./systemd/soloist.service` if installing from a local git clone):
   ```bash
   mkdir -p ~/.config/systemd/user
   cp ~/.config/omarchy/plugins/io.github.nordbergmikael.dotui/systemd/soloist.service ~/.config/systemd/user/soloist.service
   systemctl --user daemon-reload
   systemctl --user enable --now soloist.service
   ```
3. Pair once by opening Spotify on your phone or another device and selecting your Soloist device under **Spotify Connect**.
4. **Lossless audio (optional):** Soloist supports up to 24-bit/44.1 kHz FLAC. Select your Soloist device in Spotify Connect → device audio quality settings in the official Spotify app and choose **Lossless**.

### 2. Set up Spotify Web API (Playlists, Search & Library)

Playback, queue, and controls work immediately with Soloist alone. To browse playlists, search Spotify, and explore your library inside DotUI:

1. Open the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) and create an app (e.g. `DotUI`).
2. Under **Redirect URIs**, add:
   ```text
   http://127.0.0.1:8888/callback
   ```
3. Copy your **Client ID** (no Client Secret is needed — DotUI uses OAuth 2.0 PKCE).
4. Open the DotUI panel, paste your Client ID, and click **Sign in with Spotify**.

> **Note on Spotify's 2026 Development Mode:** Spotify restricts fetching track lists for playlists you don't own or collaborate on, and omits Spotify-owned editorial/algorithmic playlists from `/me/playlists`. DotUI handles this smoothly:
> - Opening a restricted playlist shows a direct **Play playlist** card so you can start playback via Soloist and see upcoming tracks in the **Queue** tab.
> - Use **Pin playlist** (`󰐃`) at the top of the **Playlists** tab to paste any Spotify playlist link or URI (e.g. *Discover Weekly*, *Daily Mix*, or a friend's playlist) and play it with one click.

---

## Usage

### Bar Interactions

| Action | Behavior |
|---|---|
| Left click | Open / close DotUI panel |
| Right click | Play / pause |
| Middle click | Next track |
| Scroll wheel | Adjust Soloist volume (`±volumeStep`) |

### Tips

- **Enable Lossless audio (FLAC):** Soloist supports up to 24-bit/44.1 kHz Lossless audio. Open an official Spotify client (mobile or desktop), connect to your Soloist device under **Spotify Connect**, open the device's **Audio Quality** settings, and set quality to **Lossless**. Soloist will keep using Lossless automatically whenever you play through DotUI.
- **Click the artist name** next to the album art to jump directly to **Search → Artists** for that artist.
- **Click or drag** on the spectrum bars to seek within the current track (right-click toggles spectrum on/off).
- **Pin any playlist** via the **Pin playlist** button at the top of the **Playlists** tab.

### Keyboard Shortcuts (inside panel)

| Key | Action |
|---|---|
| `?` | Toggle keyboard shortcuts help |
| `Esc` | Close help → close pin form / unfocus input → exit drill-down → close panel |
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
| `f` | Like / unlike current track (save to Liked Songs) |
| `v` | Toggle spectrum visualizer (`Bars` / `Off`) |
| `a` | Activate Soloist as the active Connect device |
| `+` / `-` | Volume up / down |

### IPC & Hyprland Keybindings

DotUI exposes `ShellIpc` on `io.github.nordbergmikael.dotui`:

```bash
omarchy-shell io.github.nordbergmikael.dotui toggle
omarchy-shell io.github.nordbergmikael.dotui playPause
omarchy-shell io.github.nordbergmikael.dotui next
omarchy-shell io.github.nordbergmikael.dotui prev
```

Example binding for `~/.config/hypr/bindings.lua`:

```lua
o.bind("SUPER SHIFT, M", "exec, omarchy-shell io.github.nordbergmikael.dotui toggle")
```

---

## Configuration & Storage

All settings can be configured in the Omarchy shell plugin settings UI or overridden in `~/.config/omarchy/shell.json`:

| Setting | Default | Description |
|---|---|---|
| `visualizerMode` | `"bars"` | Panel audio visualizer (`"bars"` or `"off"`). |
| `barVisualizer` | `true` | Live 4-bar mini-EQ in the top bar while playing. Set `false` for `0%` background CPU when the panel is closed. |
| `barTrackPeek` | `true` | Briefly slide out track title & artist in the bar for 4.5s when a new song starts while the panel is closed. |
| `ambientGlow` | `true` | Subtle blurred album-art glow behind Now Playing. |
| `showAudioFormat` | `true` | Show live PipeWire sample rate & format pill beside the device name. |
| `volumeStep` | `5` | Volume percentage change per scroll-wheel step (`1`–`20`). |
| `pauseOnLock` | `false` | Automatically pause Soloist playback when the Wayland/Hyprland screen locks (`0%` idle CPU when off or paused). |
| `redirectPort` | `8888` | Local `127.0.0.1` callback port for Spotify PKCE sign-in. |
| `clientId` | `""` | Optional override for the Client ID saved in `~/.config/dotui/config.json`. |
| `soloistDataDir` | `""` | Optional path override for Soloist's `ws.addr` / `ws.port` directory. |
| `wsEndpoint` | `""` | Optional loopback override, e.g. `127.0.0.1:9090`. |

### Local Files

- Client ID config: `~/.config/dotui/config.json` (`0600`)
- UI preferences (from in-panel Settings `󰒓`): `~/.config/dotui/prefs.json` (`0600`)
- Pinned playlists: `~/.config/dotui/pinned.json` (`0600`)
- OAuth tokens: `~/.local/state/dotui/tokens.json` (`0600`, never stored in `shell.json`)
- Auto-compiled C visualizer binary: `~/.cache/dotui/dotui-meter`

---

## Removal / Uninstall

Remove the plugin from Omarchy shell:

```bash
omarchy plugin remove io.github.nordbergmikael.dotui
```

Optionally remove local DotUI config, tokens, pinned playlists, and cached visualizer binary:

```bash
rm -rf ~/.config/dotui ~/.local/state/dotui ~/.cache/dotui
```

If you also installed the optional Soloist user service and no longer need it:

```bash
systemctl --user disable --now soloist.service
rm -f ~/.config/systemd/user/soloist.service
systemctl --user daemon-reload
```

---

## Development & Testing

```bash
python3 -m unittest discover -s tests -v
omarchy plugin validate .
```

## License

MIT — see [LICENSE](LICENSE).

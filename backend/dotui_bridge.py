#!/usr/bin/env python3
"""Zero-dependency Python 3 bridge between DotUI QML and local Spotify Soloist WebSocket.

Speaks NDJSON over stdin/stdout with Service.qml while maintaining a persistent
RFC 6455 WebSocket connection to a local Soloist instance on loopback.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from audio_meter import PipeWireAudioMeter
from pinned_playlists import PinnedPlaylistsStore, parse_playlist_input
from prefs_store import PrefsStore
from safe_fs import sanitize_https_url as _safe_https_url, xdg_base_dir
from spotify_api import SpotifyApiClient, SpotifyApiError, SpotifyForbiddenError
from spotify_auth import SpotifyAuthError, SpotifyAuthManager

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME_BYTES = 2 * 1024 * 1024  # 2 MiB safety cap per message
MAX_TEXT_LEN = 300
MAX_URL_LEN = 1024
MAX_QUEUE_ITEMS = 100
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
SOLOIST_DOWNLOADS_URL = "https://developer.spotify.com/documentation/soloist/reference/downloads-and-updates"
SOLOIST_LIFETIME_DAYS = 90
SOLOIST_WARN_DAYS = 14
SOLOIST_VER_RE = re.compile(r"\bsoloist\s+([0-9]+(?:\.[0-9]+)+)\b", re.IGNORECASE)
SOLOIST_BUILD_TS_RE = re.compile(r"\bbuild\s+(\d{9,12})\b")
SOLOIST_YYYYMMDD_RE = re.compile(r"\((\d{8})\)")
SPOTIFY_URI_RE = re.compile(
    r"^spotify:((track|album|playlist|artist|episode|show):[A-Za-z0-9]+|user:[A-Za-z0-9._-]+:collection)$"
)


def parse_soloist_version(output: str, now_ts: float | None = None) -> dict[str, Any] | None:
    """Parse `soloist --version` output and compute 90-day build expiration."""
    text = str(output or "").strip()
    if not text:
        return None
    vm = SOLOIST_VER_RE.search(text)
    version = vm.group(1) if vm else ""
    build_ts: float | None = None
    tm = SOLOIST_BUILD_TS_RE.search(text)
    if tm:
        try:
            build_ts = float(int(tm.group(1)))
        except ValueError:
            build_ts = None
    if build_ts is None:
        dm = SOLOIST_YYYYMMDD_RE.search(text)
        if dm:
            try:
                dt = datetime.strptime(dm.group(1), "%Y%m%d").replace(tzinfo=timezone.utc)
                build_ts = dt.timestamp()
            except ValueError:
                build_ts = None
    if build_ts is None:
        return None

    now = time.time() if now_ts is None else float(now_ts)
    expires_ts = build_ts + SOLOIST_LIFETIME_DAYS * 86400.0
    remaining_sec = expires_ts - now
    expired = remaining_sec <= 0
    days_remaining = 0 if expired else int(math.ceil(remaining_sec / 86400.0))
    build_date = datetime.fromtimestamp(build_ts, tz=timezone.utc).strftime("%Y-%m-%d")
    expires_date = datetime.fromtimestamp(expires_ts, tz=timezone.utc).strftime("%Y-%m-%d")
    return {
        "version": bound_text(version, 40),
        "buildDate": build_date,
        "expiresDate": expires_date,
        "daysRemaining": days_remaining,
        "expiringSoon": (not expired) and days_remaining <= SOLOIST_WARN_DAYS,
        "expired": expired,
    }


def probe_soloist_version() -> dict[str, Any] | None:
    candidates: list[str] = []
    which_bin = shutil.which("soloist")
    if which_bin:
        candidates.append(which_bin)
    local_bin = Path.home() / ".local" / "bin" / "soloist"
    if local_bin.is_file():
        candidates.append(str(local_bin))
    usr_local = Path("/usr/local/bin/soloist")
    if usr_local.is_file():
        candidates.append(str(usr_local))

    seen: set[str] = set()
    for binary in candidates:
        if binary in seen:
            continue
        seen.add(binary)
        try:
            proc = subprocess.run(
                [binary, "--version"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            parsed = parse_soloist_version((proc.stdout or "") + "\n" + (proc.stderr or ""))
            if parsed is not None:
                return parsed
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def is_hyprland_monitors_locked(monitors: Any) -> bool:
    """Return True when Hyprland reports an active Wayland session lock on any monitor."""
    if not isinstance(monitors, list):
        return False
    for mon in monitors:
        if not isinstance(mon, dict):
            continue
        blocked = mon.get("solitaryBlockedBy")
        if isinstance(blocked, list) and "LOCK" in blocked:
            return True
    return False


def is_hyprland_session_locked() -> bool:
    """Query Hyprland's local IPC socket for an active ext-session-lock-v1 lock."""
    sig = (os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or "").strip()
    runtime = (os.environ.get("XDG_RUNTIME_DIR") or "").strip()
    if (
        not sig
        or not runtime
        or "\x00" in sig
        or "\x00" in runtime
        or "/" in sig
        or "\\" in sig
        or sig in (".", "..")
    ):
        return False
    runtime_path = Path(runtime)
    if not runtime_path.is_absolute() or ".." in runtime_path.parts:
        return False
    sock_path = runtime_path / "hypr" / sig / ".socket.sock"
    if not sock_path.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            sock.connect(str(sock_path))
            sock.sendall(b"j/monitors")
            chunks: list[bytes] = []
            total = 0
            max_ipc_bytes = 1 * 1024 * 1024
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                total += len(data)
                if total > max_ipc_bytes:
                    return False
                chunks.append(data)
        return is_hyprland_monitors_locked(json.loads(b"".join(chunks).decode("utf-8", errors="replace")))
    except (OSError, ValueError, json.JSONDecodeError):
        return False


def bound_text(value: Any, max_len: int = MAX_TEXT_LEN) -> str:
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max(1, max_len - 1)] + "…"
    return text


def sanitize_https_url(value: Any) -> str:
    return _safe_https_url(value, max_len=MAX_URL_LEN)


def is_valid_spotify_uri(uri: Any) -> bool:
    return isinstance(uri, str) and bool(SPOTIFY_URI_RE.match(uri.strip()))


def is_loopback_host(host: str) -> bool:
    normalized = host.strip().lower().strip("[]")
    return normalized in LOOPBACK_HOSTS


def parse_ws_endpoint(raw: str) -> tuple[str, int] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if "://" not in text:
        text = "ws://" + text
    parsed = urlparse(text)
    if parsed.scheme not in ("ws", "http"):
        return None
    host = parsed.hostname or ""
    port = parsed.port
    if not host or port is None or not (1 <= port <= 65535):
        return None
    if not is_loopback_host(host):
        return None
    return (host, port)


def default_soloist_data_dir() -> Path:
    return xdg_base_dir("XDG_DATA_HOME", ".local/share") / "soloist"


def default_soloist_state_dir() -> Path:
    return xdg_base_dir("XDG_STATE_HOME", ".local/state") / "soloist"


def copy_to_clipboard(text: str) -> bool:
    """Copy a short string to the Wayland clipboard via wl-copy without blocking."""
    clean = str(text or "")
    if not clean or len(clean) > 2048:
        return False
    wl_copy = shutil.which("wl-copy")
    if not wl_copy:
        return False
    try:
        subprocess.Popen(
            [wl_copy, "--", clean],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError:
        return False


def _read_small_regular_file(path: Path, max_bytes: int = 256) -> str | None:
    fd = -1
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        raw = os.read(fd, max_bytes + 1)
        if len(raw) > max_bytes:
            return None
        return raw.decode("utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def discover_ws_endpoint(
    data_dir: str = "",
    ws_endpoint: str = "",
) -> tuple[str, int, str] | None:
    """Resolve local Soloist WebSocket host/port from override or runtime files."""
    if ws_endpoint and ws_endpoint.strip():
        parsed = parse_ws_endpoint(ws_endpoint)
        if not parsed:
            return None
        return (parsed[0], parsed[1], "override")

    if data_dir and data_dir.strip():
        candidates = [Path(os.path.expanduser(data_dir.strip()))]
    else:
        data_path = default_soloist_data_dir()
        state_path = default_soloist_state_dir()
        candidates = [data_path] if state_path == data_path else [data_path, state_path]

    for base in candidates:
        if base.is_symlink():
            continue
        addr_file = base / "ws.addr"
        port_file = base / "ws.port"
        host = _read_small_regular_file(addr_file, max_bytes=256)
        port_raw = _read_small_regular_file(port_file, max_bytes=32)
        if host is None or port_raw is None:
            continue
        try:
            port = int(port_raw)
        except ValueError:
            continue

        if is_loopback_host(host) and (1 <= port <= 65535):
            return (host, port, str(base))
    return None


def _pick_cover_url(covers: Any) -> str:
    if not isinstance(covers, list):
        return ""
    preferred_order = {"large": 0, "medium": 1, "default": 2, "small": 3}
    ranked: list[tuple[int, str]] = []
    for entry in covers:
        if not isinstance(entry, dict):
            continue
        url = sanitize_https_url(entry.get("url"))
        if not url:
            continue
        size = str(entry.get("size", "")).lower()
        ranked.append((preferred_order.get(size, 5), url))
    if not ranked:
        return ""
    ranked.sort(key=lambda pair: pair[0])
    return ranked[0][1]


def normalize_entity(entity: Any) -> dict[str, Any]:
    """Extract normalized track/context metadata from Soloist's decorations envelope."""
    if not isinstance(entity, dict):
        return {
            "uri": "",
            "entityType": "",
            "title": "",
            "artist": "",
            "primaryArtist": "",
            "album": "",
            "artUrl": "",
            "durationMs": 0,
        }

    uri = bound_text(entity.get("uri", ""), 160)
    entity_type = bound_text(entity.get("entity_type") or entity.get("type") or "", 40)
    decorations = entity.get("decorations") if isinstance(entity.get("decorations"), dict) else {}

    # Title
    identity = decorations.get("identity") if isinstance(decorations.get("identity"), dict) else {}
    title = bound_text(identity.get("name") or entity.get("name") or entity.get("title") or "")

    # Artists / creators
    artist_names: list[str] = []
    creators = decorations.get("creators")
    if isinstance(creators, list):
        for creator in creators[:10]:
            if not isinstance(creator, dict):
                continue
            c_ent = creator.get("entity") if isinstance(creator.get("entity"), dict) else creator
            c_dec = c_ent.get("decorations") if isinstance(c_ent.get("decorations"), dict) else {}
            c_id = c_dec.get("identity") if isinstance(c_dec.get("identity"), dict) else {}
            c_name = bound_text(c_id.get("name") or c_ent.get("name") or "")
            if c_name:
                artist_names.append(c_name)
    if not artist_names:
        flat_artists = entity.get("artists")
        if isinstance(flat_artists, list):
            for a in flat_artists[:10]:
                if isinstance(a, dict):
                    a_name = bound_text(a.get("name") or "")
                else:
                    a_name = bound_text(a)
                if a_name:
                    artist_names.append(a_name)
        elif isinstance(entity.get("artist"), str):
            a_name = bound_text(entity.get("artist"))
            if a_name:
                artist_names.append(a_name)
    artist = bound_text(", ".join(artist_names))

    # Album / parent
    parent = decorations.get("parent") if isinstance(decorations.get("parent"), dict) else {}
    parent_ent = parent.get("entity") if isinstance(parent.get("entity"), dict) else parent
    parent_dec = parent_ent.get("decorations") if isinstance(parent_ent.get("decorations"), dict) else {}
    parent_id = parent_dec.get("identity") if isinstance(parent_dec.get("identity"), dict) else {}
    album_raw = parent_id.get("name") or ""
    if not album_raw:
        flat_album = entity.get("album")
        if isinstance(flat_album, dict):
            album_raw = flat_album.get("name") or ""
        elif isinstance(flat_album, str):
            album_raw = flat_album
    album = bound_text(album_raw)

    # Cover art
    visual = decorations.get("visual_identity") if isinstance(decorations.get("visual_identity"), dict) else {}
    art_url = _pick_cover_url(visual.get("cover"))
    if not art_url:
        art_url = sanitize_https_url(entity.get("image_url") or entity.get("art_url") or "")

    # Duration
    playback = decorations.get("playback") if isinstance(decorations.get("playback"), dict) else {}
    duration_raw = playback.get("duration_ms", entity.get("duration_ms", 0))
    try:
        duration_ms = max(0, int(duration_raw or 0))
    except (TypeError, ValueError):
        duration_ms = 0

    return {
        "uri": uri,
        "entityType": entity_type,
        "title": title,
        "artist": artist,
        "primaryArtist": artist_names[0] if artist_names else artist,
        "album": album,
        "artUrl": art_url,
        "durationMs": duration_ms,
    }


def repeat_commands_for_mode(mode: str) -> list[dict[str, Any]]:
    """Build Soloist's 2-step repeat command sequence for off/context/track."""
    normalized = (mode or "off").strip().lower()
    if normalized == "context":
        return [
            {"type": "command", "command": "set_repeat_track", "enabled": False},
            {"type": "command", "command": "set_repeat_context", "enabled": True},
        ]
    if normalized == "track":
        return [
            {"type": "command", "command": "set_repeat_context", "enabled": False},
            {"type": "command", "command": "set_repeat_track", "enabled": True},
        ]
    return [
        {"type": "command", "command": "set_repeat_track", "enabled": False},
        {"type": "command", "command": "set_repeat_context", "enabled": False},
    ]


class SoloistState:
    """Normalized playback, auth, and queue state mirrored to QML."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.logged_in: bool = False
        self.is_active: bool = False
        self.device_name: str = ""
        self.status: str = "idle"
        self.track: dict[str, Any] = normalize_entity(None)
        self.context: dict[str, Any] = normalize_entity(None)
        self.position_ms: int = 0
        self.position_timestamp_ms: int = 0
        self.speed: float = 1.0
        self.volume: int = 40
        self.shuffle: bool = False
        self.repeat_mode: str = "off"
        self.queue: list[dict[str, Any]] = []

    def _apply_position(self, pos: Any) -> None:
        if isinstance(pos, dict):
            try:
                self.position_ms = max(0, int(pos.get("position_ms", self.position_ms)))
            except (TypeError, ValueError):
                pass
            try:
                self.position_timestamp_ms = max(0, int(pos.get("timestamp_ms", int(time.time() * 1000))))
            except (TypeError, ValueError):
                self.position_timestamp_ms = int(time.time() * 1000)
            try:
                self.speed = float(pos.get("speed", 1.0))
            except (TypeError, ValueError):
                self.speed = 1.0
        elif isinstance(pos, (int, float)):
            self.position_ms = max(0, int(pos))
            self.position_timestamp_ms = int(time.time() * 1000)

    def _apply_options(self, options: Any, fallback_msg: dict[str, Any]) -> None:
        src = options if isinstance(options, dict) else fallback_msg
        if "shuffle" in src:
            self.shuffle = bool(src.get("shuffle"))
        if "repeat" in src and isinstance(src.get("repeat"), str):
            rep = src["repeat"].strip().lower()
            if rep in ("off", "context", "track"):
                self.repeat_mode = rep
        elif "repeat_track" in src or "repeat_context" in src:
            if bool(src.get("repeat_track")):
                self.repeat_mode = "track"
            elif bool(src.get("repeat_context")):
                self.repeat_mode = "context"
            else:
                self.repeat_mode = "off"

    def _apply_queue(self, items: Any) -> None:
        if not isinstance(items, list):
            return
        normalized: list[dict[str, Any]] = []
        for entry in items[:MAX_QUEUE_ITEMS]:
            if not isinstance(entry, dict):
                continue
            ent = entry.get("item") if isinstance(entry.get("item"), dict) else entry
            item = normalize_entity(ent)
            if item["title"] or item["uri"]:
                item["source"] = bound_text(entry.get("source", ""), 32)
                normalized.append(item)
        self.queue = normalized

    def apply_event(self, msg: dict[str, Any]) -> bool:
        """Apply an incoming Soloist WS event. Returns True if state snapshot should be emitted."""
        ev_type = str(msg.get("type", "")).strip()
        if ev_type == "auth_state":
            self.logged_in = bool(msg.get("logged_in", False))
            if "is_active" in msg:
                self.is_active = bool(msg.get("is_active"))
            if "device_name" in msg:
                self.device_name = bound_text(msg.get("device_name"), 120)
            return True

        if ev_type in ("playback_state", "playback_changed"):
            if "status" in msg:
                self.status = bound_text(msg.get("status"), 32).lower() or "idle"
            if "item" in msg:
                self.track = normalize_entity(msg.get("item"))
            if "context" in msg:
                self.context = normalize_entity(msg.get("context"))
            if "position" in msg:
                self._apply_position(msg.get("position"))
            elif "position_ms" in msg:
                self._apply_position(msg.get("position_ms"))
            if "volume" in msg:
                try:
                    self.volume = max(0, min(100, int(msg.get("volume"))))
                except (TypeError, ValueError):
                    pass
            if "is_active" in msg:
                self.is_active = bool(msg.get("is_active"))
            if "device_name" in msg:
                self.device_name = bound_text(msg.get("device_name"), 120)
            self._apply_options(msg.get("options"), msg)
            return True

        if ev_type == "track_changed":
            if "item" in msg:
                self.track = normalize_entity(msg.get("item"))
            if "position" in msg:
                self._apply_position(msg.get("position"))
            else:
                self.position_ms = 0
                self.position_timestamp_ms = int(time.time() * 1000)
            return True

        if ev_type == "position_sync":
            if "position" in msg:
                self._apply_position(msg.get("position"))
            elif "position_ms" in msg:
                self._apply_position(msg.get("position_ms"))
            return True

        if ev_type == "device_changed":
            if "is_active" in msg:
                self.is_active = bool(msg.get("is_active"))
            if "volume" in msg:
                try:
                    self.volume = max(0, min(100, int(msg.get("volume"))))
                except (TypeError, ValueError):
                    pass
            if "device_name" in msg:
                self.device_name = bound_text(msg.get("device_name"), 120)
            return True

        if ev_type == "context_changed":
            if "context" in msg:
                self.context = normalize_entity(msg.get("context"))
            return True

        if ev_type == "options_changed":
            self._apply_options(msg.get("options"), msg)
            return True

        if ev_type == "volume_changed":
            if "volume" in msg:
                try:
                    self.volume = max(0, min(100, int(msg.get("volume"))))
                except (TypeError, ValueError):
                    pass
            return True

        if ev_type in ("queue_changed", "queue"):
            if "upcoming" in msg:
                items = msg.get("upcoming")
            elif "items" in msg:
                items = msg.get("items")
            else:
                items = msg.get("queue")
            self._apply_queue(items)
            return True

        return False

    def snapshot(self) -> dict[str, Any]:
        return {
            "loggedIn": self.logged_in,
            "isActiveDevice": self.is_active,
            "deviceName": self.device_name,
            "playbackStatus": self.status,
            "isPlaying": self.status == "playing",
            "trackUri": self.track["uri"],
            "trackTitle": self.track["title"],
            "trackArtist": self.track["artist"],
            "trackPrimaryArtist": self.track.get("primaryArtist") or self.track["artist"],
            "trackAlbum": self.track["album"],
            "trackArtUrl": self.track["artUrl"],
            "durationMs": self.track["durationMs"],
            "contextUri": self.context["uri"],
            "contextName": self.context["title"],
            "contextType": self.context["entityType"],
            "positionMs": self.position_ms,
            "positionTimestampMs": self.position_timestamp_ms,
            "speed": self.speed,
            "volume": self.volume,
            "shuffle": self.shuffle,
            "repeatMode": self.repeat_mode,
            "queueItems": self.queue,
        }


class WebSocketError(Exception):
    pass


class LoopbackWebSocketClient:
    """Minimal RFC 6455 WebSocket client restricted to loopback connections."""

    def __init__(self, host: str, port: int, timeout: float = 5.0) -> None:
        if not is_loopback_host(host):
            raise WebSocketError(f"Refusing non-loopback host: {host}")
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._recv_buf = bytearray()

    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        host_header = f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"
        request = (
            f"GET / HTTP/1.1\r\n"
            f"Host: {host_header}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        sock.sendall(request)

        # Read HTTP upgrade response headers
        raw = bytearray()
        while b"\r\n\r\n" not in raw:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise WebSocketError("Connection closed during WebSocket handshake")
            raw.extend(chunk)
            if len(raw) > 16384:
                sock.close()
                raise WebSocketError("WebSocket handshake header too large")

        header_end = raw.index(b"\r\n\r\n")
        header_bytes = bytes(raw[:header_end])
        leftover = raw[header_end + 4 :]

        lines = header_bytes.decode("iso-8859-1").split("\r\n")
        if not lines or "101" not in lines[0]:
            sock.close()
            raise WebSocketError(f"Unexpected WebSocket handshake status: {lines[0] if lines else ''}")

        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        expected_accept = base64.b64encode(
            hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        if headers.get("sec-websocket-accept") != expected_accept:
            sock.close()
            raise WebSocketError("Invalid Sec-WebSocket-Accept header")

        self._recv_buf = bytearray(leftover)
        sock.settimeout(None)
        self._sock = sock

    def _read_exact(self, n: int) -> bytes:
        assert self._sock is not None
        while len(self._recv_buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._recv_buf)))
            if not chunk:
                raise WebSocketError("WebSocket connection closed")
            self._recv_buf.extend(chunk)
        out = bytes(self._recv_buf[:n])
        del self._recv_buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._sock is None:
            raise WebSocketError("WebSocket is not connected")
        mask = secrets.token_bytes(4)
        length = len(payload)
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self._sock.sendall(bytes(header) + masked)

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def send_json(self, obj: dict[str, Any]) -> None:
        self.send_text(json.dumps(obj, separators=(",", ":")))

    def recv_text(self) -> str | None:
        """Read next complete text message, automatically replying to pings."""
        fragments: list[bytes] = []
        total_bytes = 0
        while True:
            hdr = self._read_exact(2)
            fin = bool(hdr[0] & 0x80)
            opcode = hdr[0] & 0x0F
            masked = bool(hdr[1] & 0x80)
            length = hdr[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]

            if opcode >= 0x8 and length > 125:
                raise WebSocketError("Control frame payload too large")
            if length > MAX_FRAME_BYTES:
                raise WebSocketError(f"Frame exceeds {MAX_FRAME_BYTES} bytes")

            mask_key = self._read_exact(4) if masked else b""
            payload = self._read_exact(length) if length > 0 else b""
            if masked:
                payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                try:
                    self._send_frame(0x8, b"")
                except OSError:
                    pass
                return None
            if opcode == 0x9:  # Ping
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode in (0x1, 0x0):  # Text or continuation
                total_bytes += len(payload)
                if total_bytes > MAX_FRAME_BYTES:
                    raise WebSocketError("Fragmented message exceeds size cap")
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")
            else:
                # Ignore binary/unknown opcodes safely
                continue

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass


class DotuiBridge:
    """Supervises the Soloist WebSocket connection and NDJSON stdin/stdout protocol."""

    def __init__(self, emit: Callable[[dict[str, Any]], None] | None = None) -> None:
        self._emit_fn = emit or self._stdout_emit
        self._emit_lock = threading.Lock()
        self._ws_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._ws: LoopbackWebSocketClient | None = None
        self._state = SoloistState()
        self._web_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="dotui-web")
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._data_dir: str = ""
        self._ws_endpoint: str = ""
        self._last_version_probe: float = 0.0
        self._pause_on_lock: bool = False
        self._lock_wake = threading.Event()
        self._lock_thread: threading.Thread | None = None
        self._auth = SpotifyAuthManager(
            on_status_change=lambda status: self.emit({"event": "web_auth", "data": status})
        )
        self._api = SpotifyApiClient(self._auth)
        self._pinned = PinnedPlaylistsStore()
        self._prefs = PrefsStore()
        self._meter = PipeWireAudioMeter(
            emit_meter=lambda frame: self.emit({"event": "audio_meter", "data": frame}),
            emit_format=lambda fmt: self.emit({"event": "audio_format", "data": fmt}),
        )

    def _stdout_emit(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    def emit(self, payload: dict[str, Any]) -> None:
        with self._emit_lock:
            self._emit_fn(payload)

    def _send_soloist(self, cmd: dict[str, Any]) -> bool:
        with self._ws_lock:
            ws = self._ws
        if ws is None:
            self.emit({"event": "command_error", "message": "Soloist is not connected"})
            return False
        try:
            ws.send_json(cmd)
            return True
        except (OSError, WebSocketError) as exc:
            self.emit({"event": "command_error", "message": bound_text(str(exc), 200)})
            return False

    def handle_action(self, msg: dict[str, Any]) -> None:
        action = str(msg.get("action", "")).strip()
        if action == "configure":
            new_dir = str(msg.get("soloistDataDir", "") or "").strip()
            new_ep = str(msg.get("wsEndpoint", "") or "").strip()
            changed = (new_dir != self._data_dir) or (new_ep != self._ws_endpoint)
            self._data_dir = new_dir
            self._ws_endpoint = new_ep
            if changed:
                self._force_reconnect()
            return

        if action == "reconnect":
            self._web_pool.submit(self._check_soloist_version)
            self._force_reconnect()
            return

        if action == "open_soloist_downloads":
            try:
                subprocess.Popen(
                    ["xdg-open", SOLOIST_DOWNLOADS_URL],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError:
                pass
            return

        if action == "play":
            uri = str(msg.get("uri", "") or "").strip()
            if uri:
                if not is_valid_spotify_uri(uri):
                    self.emit({"event": "command_error", "message": "Invalid Spotify URI"})
                    return
                self._send_soloist({"type": "command", "command": "play", "uri": uri})
            else:
                self._send_soloist({"type": "command", "command": "play"})
            return

        if action == "pause":
            self._send_soloist({"type": "command", "command": "pause"})
            return

        if action == "resume":
            self._send_soloist({"type": "command", "command": "play"})
            return

        if action == "play_pause":
            with self._state_lock:
                is_playing = self._state.status == "playing"
            cmd = "pause" if is_playing else "play"
            self._send_soloist({"type": "command", "command": cmd})
            return

        if action == "next":
            self._send_soloist({"type": "command", "command": "skip_next"})
            return

        if action == "prev":
            self._send_soloist({"type": "command", "command": "skip_prev"})
            return

        if action == "seek":
            try:
                pos_ms = max(0, int(msg.get("position_ms", 0)))
            except (TypeError, ValueError):
                return
            self._send_soloist({"type": "command", "command": "seek", "position_ms": pos_ms})
            return

        if action == "set_volume":
            try:
                vol = max(0, min(100, int(msg.get("volume", 40))))
            except (TypeError, ValueError):
                return
            self._send_soloist({"type": "command", "command": "set_volume", "volume": vol})
            return

        if action == "set_shuffle":
            enabled = bool(msg.get("enabled", False))
            self._send_soloist({"type": "command", "command": "set_shuffle", "enabled": enabled})
            return

        if action == "set_repeat":
            mode = str(msg.get("mode", "off"))
            for cmd in repeat_commands_for_mode(mode):
                self._send_soloist(cmd)
            return

        if action == "cycle_repeat":
            order = {"off": "context", "context": "track", "track": "off"}
            with self._state_lock:
                cur_mode = self._state.repeat_mode
            next_mode = order.get(cur_mode, "off")
            for cmd in repeat_commands_for_mode(next_mode):
                self._send_soloist(cmd)
            return

        if action == "add_to_queue":
            uri = str(msg.get("uri", "") or "").strip()
            if not is_valid_spotify_uri(uri):
                self.emit({"event": "command_error", "message": "Invalid Spotify URI"})
                return
            self._send_soloist({"type": "command", "command": "add_to_queue", "uri": uri})
            return

        if action == "activate":
            self._send_soloist({"type": "command", "command": "activate"})
            return

        if action == "deactivate":
            self._send_soloist({"type": "command", "command": "deactivate"})
            return

        if action == "get_queue":
            try:
                limit = max(1, min(MAX_QUEUE_ITEMS, int(msg.get("limit", 20))))
            except (TypeError, ValueError):
                limit = 20
            self._send_soloist({"type": "command", "command": "get_queue", "limit": limit})
            return

        if action == "web_configure":
            try:
                redirect_port = int(msg.get("redirectPort") or 8888)
            except (TypeError, ValueError):
                redirect_port = 8888
            self._auth.configure(
                client_id_override=str(msg.get("clientId", "") or ""),
                redirect_port=redirect_port,
            )
            return

        if action == "web_set_client_id":
            self._auth.save_client_id(str(msg.get("clientId", "") or ""))
            return

        if action == "copy_text":
            copy_to_clipboard(str(msg.get("text", "") or ""))
            return

        if action == "web_login":
            cid = str(msg.get("clientId", "") or "").strip()
            if cid and cid != self._auth.effective_client_id():
                if not self._auth.save_client_id(cid):
                    return
            try:
                self._auth.start_login()
            except SpotifyAuthError as exc:
                self.emit({"event": "command_error", "message": bound_text(str(exc), 200)})
            return

        if action == "web_cancel_login":
            self._auth.cancel_login()
            return

        if action == "web_logout":
            self._auth.logout()
            return

        if action == "meter_configure":
            self._meter.configure(
                enabled=bool(msg.get("enabled", False)),
                high_rate=bool(msg.get("highRate", False)),
            )
            return

        if action == "pin_playlist":
            self._web_pool.submit(self._run_pin_playlist, msg)
            return

        if action == "unpin_playlist":
            pid = str(msg.get("playlistId") or "").strip()
            try:
                self._pinned.remove(pid)
            except OSError:
                pass
            self.emit({"event": "pinned_playlists", "data": {"items": self._pinned.list_items()}})
            return

        if action == "save_prefs":
            try:
                updated = self._prefs.update(msg.get("prefs"))
            except OSError:
                updated = self._prefs.get_all()
            self.emit({"event": "prefs", "data": updated})
            return

        if action == "set_pause_on_lock":
            enabled = bool(msg.get("enabled", False))
            self._pause_on_lock = enabled
            if enabled and (self._lock_thread is None or not self._lock_thread.is_alive()):
                self._lock_thread = threading.Thread(target=self._lock_watch_loop, daemon=True)
                self._lock_thread.start()
            self._lock_wake.set()
            return

        if action in (
            "web_playlists",
            "web_playlist_items",
            "web_search",
            "web_library",
            "web_artist_detail",
            "web_album_tracks",
            "web_check_saved",
            "web_toggle_saved",
        ):
            self._web_pool.submit(self._run_web_api_action, action, msg)
            return

    def _run_web_api_action(self, action: str, msg: dict[str, Any]) -> None:
        req_id = msg.get("requestId", 0)
        try:
            if action == "web_playlists":
                data = self._api.get_playlists(limit=20, offset=int(msg.get("offset") or 0))
            elif action == "web_playlist_items":
                data = self._api.get_playlist_items(
                    str(msg.get("playlistId") or ""),
                    limit=30,
                    offset=int(msg.get("offset") or 0),
                )
            elif action == "web_search":
                data = self._api.search(
                    str(msg.get("query") or ""),
                    types=str(msg.get("types") or "track,artist,album,playlist"),
                    limit=int(msg.get("limit") or 10),
                    offset=int(msg.get("offset") or 0),
                )
            elif action == "web_library":
                lib_kind = str(msg.get("kind") or "liked").strip().lower()
                if lib_kind == "recent":
                    data = self._api.get_recently_played(limit=20)
                elif lib_kind == "albums":
                    data = self._api.get_saved_albums(limit=20, offset=int(msg.get("offset") or 0))
                elif lib_kind == "artists":
                    data = self._api.get_followed_artists(limit=20, after=str(msg.get("after") or ""))
                else:
                    data = self._api.get_liked_tracks(limit=30, offset=int(msg.get("offset") or 0))
            elif action == "web_artist_detail":
                data = self._api.get_artist_detail(str(msg.get("artistId") or ""))
            elif action == "web_album_tracks":
                data = self._api.get_album_tracks(
                    str(msg.get("albumId") or ""),
                    limit=50,
                    offset=int(msg.get("offset") or 0),
                )
            elif action == "web_check_saved":
                uri = str(msg.get("uri") or "").strip()
                data = {"uri": uri, "saved": self._api.check_saved_track(uri)}
            elif action == "web_toggle_saved":
                uri = str(msg.get("uri") or "").strip()
                want_saved = bool(msg.get("saved", True))
                try:
                    if want_saved:
                        self._api.save_track(uri)
                    else:
                        self._api.remove_track(uri)
                except SpotifyForbiddenError as exc:
                    raise SpotifyApiError("Sign out and sign in again to enable liking tracks") from exc
                data = {"uri": uri, "saved": want_saved}
            else:
                return
            self.emit({"event": "web_result", "requestId": req_id, "kind": action, "data": data, "error": ""})
        except (SpotifyApiError, ValueError) as exc:
            self.emit({
                "event": "web_result",
                "requestId": req_id,
                "kind": action,
                "data": {},
                "error": bound_text(str(exc), 200),
            })

    def _run_pin_playlist(self, msg: dict[str, Any]) -> None:
        raw_input = str(msg.get("input") or "").strip()
        custom_title = str(msg.get("title") or "").strip()
        parsed = parse_playlist_input(raw_input)
        if not parsed:
            self.emit({
                "event": "pin_result",
                "ok": False,
                "error": "Invalid Spotify playlist link or URI",
            })
            return
        pid, _uri = parsed
        meta: dict[str, Any] | None = None
        try:
            meta = self._api.get_playlist_metadata(pid)
        except Exception:  # noqa: BLE001
            meta = None
        title = custom_title or (str(meta.get("title") or "") if meta else "")
        owner = str(meta.get("owner") or "") if meta else ""
        art_url = str(meta.get("artUrl") or "") if meta else ""
        item_count = int(meta.get("itemCount") or 0) if meta else 0
        try:
            self._pinned.add(
                raw_input,
                title=title,
                owner=owner,
                art_url=art_url,
                item_count=item_count,
            )
        except (ValueError, OSError) as exc:
            self.emit({"event": "pin_result", "ok": False, "error": bound_text(str(exc), 200)})
            return
        self.emit({"event": "pinned_playlists", "data": {"items": self._pinned.list_items()}})
        self.emit({"event": "pin_result", "ok": True, "error": ""})

    def _lock_watch_loop(self) -> None:
        was_locked = False
        while not self._stop.is_set():
            self._lock_wake.clear()
            if not self._pause_on_lock:
                was_locked = False
                self._lock_wake.wait(5.0)
                continue
            with self._state_lock:
                is_playing = self._state.status == "playing"
            if not is_playing:
                if was_locked:
                    if not is_hyprland_session_locked():
                        was_locked = False
                    else:
                        self._lock_wake.wait(2.0)
                        continue
                self._lock_wake.wait(5.0)
                continue
            locked = is_hyprland_session_locked()
            if locked and not was_locked:
                self._send_soloist({"type": "command", "command": "pause"})
            was_locked = locked
            self._lock_wake.wait(1.5)

    def _check_soloist_version(self) -> None:
        self._last_version_probe = time.monotonic()
        info = probe_soloist_version()
        self.emit({"event": "soloist_build", "data": info or {}})

    def _force_reconnect(self) -> None:
        with self._ws_lock:
            ws = self._ws
        if ws is not None:
            ws.close()
        self._wake.set()

    def _ws_loop(self) -> None:
        backoffs = [1.0, 2.0, 3.0, 5.0]
        attempt = 0

        while not self._stop.is_set():
            self._wake.clear()
            if time.monotonic() - self._last_version_probe >= 86400.0:
                self._web_pool.submit(self._check_soloist_version)
            discovered = discover_ws_endpoint(self._data_dir, self._ws_endpoint)
            if discovered is None:
                with self._state_lock:
                    self._state.reset()
                    snap = self._state.snapshot()
                self.emit({
                    "event": "status",
                    "connection": "disconnected",
                    "reason": "endpoint_not_found",
                    "endpoint": "",
                })
                self.emit({"event": "state", "data": snap})
                delay = backoffs[min(attempt, len(backoffs) - 1)]
                attempt += 1
                self._wake.wait(delay)
                continue

            host, port, _source = discovered
            endpoint_str = f"ws://{host}:{port}"
            self.emit({
                "event": "status",
                "connection": "connecting",
                "reason": "",
                "endpoint": endpoint_str,
            })

            ws = LoopbackWebSocketClient(host, port)
            try:
                ws.connect()
            except (OSError, WebSocketError) as exc:
                ws.close()
                self.emit({
                    "event": "status",
                    "connection": "disconnected",
                    "reason": bound_text(str(exc), 160),
                    "endpoint": endpoint_str,
                })
                delay = backoffs[min(attempt, len(backoffs) - 1)]
                attempt += 1
                self._wake.wait(delay)
                continue

            attempt = 0
            with self._ws_lock:
                self._ws = ws
            self.emit({
                "event": "status",
                "connection": "connected",
                "reason": "",
                "endpoint": endpoint_str,
            })

            try:
                while not self._stop.is_set():
                    raw = ws.recv_text()
                    if raw is None:
                        break
                    try:
                        parsed = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(parsed, dict):
                        continue
                    if parsed.get("type") == "error":
                        self.emit({
                            "event": "command_error",
                            "message": bound_text(parsed.get("message") or "Soloist error", 200),
                        })
                        continue
                    if parsed.get("type") == "command_result" and parsed.get("ok") is False:
                        self.emit({
                            "event": "command_error",
                            "message": bound_text(parsed.get("error") or "Command failed", 200),
                        })
                        continue
                    with self._state_lock:
                        was_logged_in = self._state.logged_in
                        changed = self._state.apply_event(parsed)
                        snap = self._state.snapshot() if changed else None
                        now_logged_in = self._state.logged_in
                    if changed and snap is not None:
                        self.emit({"event": "state", "data": snap})
                        if self._pause_on_lock:
                            self._lock_wake.set()
                        if not was_logged_in and now_logged_in:
                            self._send_soloist({"type": "command", "command": "get_queue", "limit": 20})
            except (OSError, WebSocketError) as exc:
                reason = bound_text(str(exc), 160)
            else:
                reason = "closed"
            finally:
                with self._ws_lock:
                    if self._ws is ws:
                        self._ws = None
                ws.close()

            if not self._stop.is_set():
                with self._state_lock:
                    self._state.reset()
                    reset_snap = self._state.snapshot()
                self.emit({
                    "event": "status",
                    "connection": "disconnected",
                    "reason": reason,
                    "endpoint": endpoint_str,
                })
                self.emit({"event": "state", "data": reset_snap})
                self._wake.wait(1.0)

    def run(self) -> None:
        self.emit({"event": "web_auth", "data": self._auth.status()})
        self.emit({"event": "pinned_playlists", "data": {"items": self._pinned.list_items()}})
        self.emit({"event": "prefs", "data": self._prefs.get_all()})
        self._web_pool.submit(self._check_soloist_version)
        worker = threading.Thread(target=self._ws_loop, daemon=True)
        worker.start()
        try:
            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict):
                    try:
                        self.handle_action(msg)
                    except Exception as exc:  # noqa: BLE001
                        self.emit({"event": "command_error", "message": bound_text(str(exc), 200)})
        finally:
            self._stop.set()
            self._lock_wake.set()
            self._meter.stop()
            self._web_pool.shutdown(wait=False, cancel_futures=True)
            self._api.close()
            self._force_reconnect()
            worker.join(timeout=2.0)
            if self._lock_thread is not None and self._lock_thread.is_alive():
                self._lock_thread.join(timeout=1.5)


def main() -> int:
    bridge = DotuiBridge()
    bridge.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Local pinned playlists storage for DotUI (~/.config/dotui/pinned.json).

Zero external dependencies. Allows users to bookmark any Spotify playlist URL,
URI, or ID (including Spotify editorial/algorithmic or followed playlists) so
Soloist can play it directly regardless of Web API Development Mode limits.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from safe_fs import (
    APP_DIR_NAME,
    atomic_write_json,
    read_json_nofollow,
    sanitize_https_url as _safe_https_url,
    xdg_base_dir,
)

MAX_PINNED_PLAYLISTS = 50
MAX_TEXT_LEN = 160
MAX_URL_LEN = 1024
SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")
SPOTIFY_URI_RE = re.compile(r"^spotify:playlist:([A-Za-z0-9]{10,40})$")
SPOTIFY_URL_PATH_RE = re.compile(r"^(?:/intl-[a-zA-Z0-9_-]+)?/playlist/([A-Za-z0-9]{10,40})/?$")


def pinned_file_path() -> Path:
    return xdg_base_dir("XDG_CONFIG_HOME", ".config") / APP_DIR_NAME / "pinned.json"


def _sanitize_text(value: Any, max_len: int = MAX_TEXT_LEN) -> str:
    if value is None:
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max(1, max_len - 1)] + "…"
    return text


def _sanitize_https_url(value: Any) -> str:
    return _safe_https_url(value, max_len=MAX_URL_LEN)


def parse_playlist_input(raw: Any) -> tuple[str, str] | None:
    """Parse a Spotify playlist URL, URI, or bare ID into (playlist_id, spotify_uri)."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or len(text) > MAX_URL_LEN:
        return None

    m = SPOTIFY_URI_RE.match(text)
    if m:
        pid = m.group(1)
        return pid, f"spotify:playlist:{pid}"

    if text.startswith(("https://", "http://")):
        parsed = urlparse(text)
        host = (parsed.hostname or "").lower()
        if host in ("open.spotify.com", "play.spotify.com"):
            pm = SPOTIFY_URL_PATH_RE.match(parsed.path or "")
            if pm:
                pid = pm.group(1)
                return pid, f"spotify:playlist:{pid}"
        return None

    if SPOTIFY_ID_RE.match(text):
        return text, f"spotify:playlist:{text}"

    return None


def _atomic_write_json(path: Path, payload: Any, file_mode: int = 0o600, dir_mode: int = 0o700) -> None:
    atomic_write_json(path, payload, file_mode=file_mode, dir_mode=dir_mode, tmp_prefix=".pinned-")


def _normalize_entry(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    parsed = parse_playlist_input(obj.get("uri") or obj.get("id") or "")
    if not parsed:
        return None
    pid, uri = parsed
    title = _sanitize_text(obj.get("title") or obj.get("name") or "") or "Pinned playlist"
    owner = _sanitize_text(obj.get("owner") or "")
    art_url = _sanitize_https_url(obj.get("artUrl") or "")
    try:
        item_count = max(0, int(obj.get("itemCount") or 0))
    except (TypeError, ValueError):
        item_count = 0
    return {
        "kind": "playlist",
        "id": pid,
        "uri": uri,
        "title": title,
        "owner": owner,
        "subtitle": owner,
        "artUrl": art_url,
        "itemCount": item_count,
        "isPinned": True,
    }


class PinnedPlaylistsStore:
    """Thread-safe local store of user-pinned Spotify playlists."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or pinned_file_path()
        self._lock = threading.Lock()
        self._items: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        raw = read_json_nofollow(self._path)
        if not isinstance(raw, list):
            return
        seen: set[str] = set()
        loaded: list[dict[str, Any]] = []
        for entry in raw:
            norm = _normalize_entry(entry)
            if norm and norm["id"] not in seen:
                seen.add(norm["id"])
                loaded.append(norm)
                if len(loaded) >= MAX_PINNED_PLAYLISTS:
                    break
        self._items = loaded

    def list_items(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._items]

    def add(
        self,
        raw_input: str,
        title: str = "",
        owner: str = "",
        art_url: str = "",
        item_count: int = 0,
    ) -> dict[str, Any]:
        parsed = parse_playlist_input(raw_input)
        if not parsed:
            raise ValueError("Invalid Spotify playlist link or URI")
        pid, uri = parsed
        clean_title = _sanitize_text(title) or "Pinned playlist"
        clean_owner = _sanitize_text(owner)
        clean_art = _sanitize_https_url(art_url)
        clean_count = max(0, int(item_count or 0))

        entry = {
            "kind": "playlist",
            "id": pid,
            "uri": uri,
            "title": clean_title,
            "owner": clean_owner,
            "subtitle": clean_owner,
            "artUrl": clean_art,
            "itemCount": clean_count,
            "isPinned": True,
        }

        with self._lock:
            next_items = [it for it in self._items if it["id"] != pid]
            next_items.insert(0, entry)
            next_items = next_items[:MAX_PINNED_PLAYLISTS]
            _atomic_write_json(self._path, next_items)
            self._items = next_items
        return dict(entry)

    def remove(self, playlist_id: str) -> bool:
        pid = str(playlist_id or "").strip()
        if not pid:
            return False
        with self._lock:
            next_items = [it for it in self._items if it["id"] != pid]
            if len(next_items) == len(self._items):
                return False
            _atomic_write_json(self._path, next_items)
            self._items = next_items
            return True

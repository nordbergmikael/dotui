#!/usr/bin/env python3
"""Local pinned playlists storage for DotUI (~/.config/dotui/pinned.json).

Zero external dependencies. Allows users to bookmark any Spotify playlist URL,
URI, or ID (including Spotify editorial/algorithmic or followed playlists) so
Soloist can play it directly regardless of Web API Development Mode limits.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

MAX_PINNED_PLAYLISTS = 50
MAX_TEXT_LEN = 160
MAX_URL_LEN = 1024
SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")
SPOTIFY_URI_RE = re.compile(r"^spotify:playlist:([A-Za-z0-9]{10,40})$")
SPOTIFY_URL_PATH_RE = re.compile(r"^(?:/intl-[a-zA-Z0-9_-]+)?/playlist/([A-Za-z0-9]{10,40})/?$")


def pinned_file_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "dotui" / "pinned.json"


def _sanitize_text(value: Any, max_len: int = MAX_TEXT_LEN) -> str:
    if value is None:
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max(1, max_len - 1)] + "…"
    return text


def _sanitize_https_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or len(url) > MAX_URL_LEN:
        return ""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    return url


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
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, dir_mode)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=".pinned-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp_name, file_mode)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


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
        if not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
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
            self._items = [it for it in self._items if it["id"] != pid]
            self._items.insert(0, entry)
            self._items = self._items[:MAX_PINNED_PLAYLISTS]
            _atomic_write_json(self._path, self._items)
        return dict(entry)

    def remove(self, playlist_id: str) -> bool:
        pid = str(playlist_id or "").strip()
        if not pid:
            return False
        with self._lock:
            before = len(self._items)
            self._items = [it for it in self._items if it["id"] != pid]
            if len(self._items) == before:
                return False
            _atomic_write_json(self._path, self._items)
            return True

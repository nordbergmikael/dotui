#!/usr/bin/env python3
"""Spotify Web API client (zero external dependencies).

Supports Spotify's 2026 Web API updates:
- Playlist items via GET /v1/playlists/{id}/items (items[].item + legacy track fallback)
- Library saved-track checks & mutations via GET /v1/me/library/contains and PUT/DELETE /v1/me/library
- Graceful handling of 403/404 on non-owned/editorial playlists (user can still play via Soloist URI)
- Search limit capped at 10 per page with pagination flags
- Strictly fixed https://api.spotify.com/v1 base, timeouts, and 2 MiB response cap
"""

from __future__ import annotations

import http.client
import json
import re
import ssl
import threading
from typing import Any, Callable
from urllib.parse import urlencode, urlparse

from safe_fs import sanitize_https_url as _safe_https_url
from spotify_auth import SpotifyAuthError, SpotifyAuthManager

API_BASE = "https://api.spotify.com/v1"
HTTP_TIMEOUT_SEC = 12.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_TEXT_LEN = 300
MAX_URL_LEN = 1024
SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")
SPOTIFY_TRACK_URI_RE = re.compile(r"^spotify:track:[A-Za-z0-9]{10,40}$")
VALID_SEARCH_TYPES = ("track", "artist", "album", "playlist")


class SpotifyApiError(Exception):
    pass


class SpotifyForbiddenError(SpotifyApiError):
    pass


class SpotifyNotFoundError(SpotifyApiError):
    pass


def _bound_text(value: Any, max_len: int = MAX_TEXT_LEN) -> str:
    if value is None:
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max(1, max_len - 1)] + "…"
    return text


def _sanitize_https_url(value: Any) -> str:
    return _safe_https_url(value, max_len=MAX_URL_LEN)


def _safe_nonneg_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _pick_image(images: Any) -> str:
    if not isinstance(images, list):
        return ""
    for img in images:
        if isinstance(img, dict):
            url = _sanitize_https_url(img.get("url"))
            if url:
                return url
    return ""


def _validate_id(entity_id: Any) -> str:
    s = str(entity_id or "").strip()
    if not SPOTIFY_ID_RE.match(s):
        raise SpotifyApiError("Invalid Spotify ID")
    return s


def _validate_track_uri(track_uri: Any) -> str:
    s = str(track_uri or "").strip()
    if not SPOTIFY_TRACK_URI_RE.match(s):
        raise SpotifyApiError("Invalid Spotify track URI")
    return s


def normalize_track(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    uri = _bound_text(obj.get("uri", ""), 160)
    if not uri.startswith("spotify:"):
        return None
    artists_raw = obj.get("artists") if isinstance(obj.get("artists"), list) else []
    artists = [_bound_text(a.get("name")) for a in artists_raw[:8] if isinstance(a, dict) and a.get("name")]
    album_obj = obj.get("album") if isinstance(obj.get("album"), dict) else {}
    return {
        "kind": "track",
        "id": _bound_text(obj.get("id", ""), 64),
        "uri": uri,
        "title": _bound_text(obj.get("name", "")),
        "artist": _bound_text(", ".join(artists)),
        "album": _bound_text(album_obj.get("name", "")),
        "artUrl": _pick_image(album_obj.get("images")),
        "durationMs": _safe_nonneg_int(obj.get("duration_ms")),
    }


def normalize_playlist(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    uri = _bound_text(obj.get("uri", ""), 160)
    if not uri.startswith("spotify:playlist:"):
        return None
    owner_obj = obj.get("owner") if isinstance(obj.get("owner"), dict) else {}
    owner = _bound_text(owner_obj.get("display_name") or owner_obj.get("id") or "")
    # 2026 API uses `items.total`; fall back to legacy `tracks.total`
    items_meta = obj.get("items") if isinstance(obj.get("items"), dict) else None
    tracks_meta = obj.get("tracks") if isinstance(obj.get("tracks"), dict) else None
    total = 0
    if items_meta and isinstance(items_meta.get("total"), int):
        total = max(0, items_meta["total"])
    elif tracks_meta and isinstance(tracks_meta.get("total"), int):
        total = max(0, tracks_meta["total"])
    return {
        "kind": "playlist",
        "id": _bound_text(obj.get("id", ""), 64),
        "uri": uri,
        "title": _bound_text(obj.get("name", "")),
        "owner": owner,
        "subtitle": owner,
        "artUrl": _pick_image(obj.get("images")),
        "itemCount": total,
    }


def normalize_album(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    uri = _bound_text(obj.get("uri", ""), 160)
    if not uri.startswith("spotify:album:"):
        return None
    artists_raw = obj.get("artists") if isinstance(obj.get("artists"), list) else []
    artists = [_bound_text(a.get("name")) for a in artists_raw[:8] if isinstance(a, dict) and a.get("name")]
    return {
        "kind": "album",
        "id": _bound_text(obj.get("id", ""), 64),
        "uri": uri,
        "title": _bound_text(obj.get("name", "")),
        "artist": _bound_text(", ".join(artists)),
        "subtitle": _bound_text(", ".join(artists)),
        "artUrl": _pick_image(obj.get("images")),
        "releaseDate": _bound_text(obj.get("release_date", ""), 32),
        "itemCount": _safe_nonneg_int(obj.get("total_tracks")),
    }


def normalize_artist(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    uri = _bound_text(obj.get("uri", ""), 160)
    if not uri.startswith("spotify:artist:"):
        return None
    genres_raw = obj.get("genres") if isinstance(obj.get("genres"), list) else []
    genres = [_bound_text(g, 40) for g in genres_raw[:3] if isinstance(g, str) and g.strip()]
    return {
        "kind": "artist",
        "id": _bound_text(obj.get("id", ""), 64),
        "uri": uri,
        "title": _bound_text(obj.get("name", "")),
        "subtitle": _bound_text(", ".join(genres)),
        "artUrl": _pick_image(obj.get("images")),
    }


class _SpotifyKeepAliveTransport:
    """Thread-safe persistent HTTPS Keep-Alive client for api.spotify.com."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ssl_ctx = ssl.create_default_context()
        self._conn: http.client.HTTPSConnection | None = None

    def _close_locked(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
            self._conn = None

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def request(self, method: str, url: str, access_token: str) -> tuple[int, dict[str, str], bytes]:
        if not url.startswith(API_BASE + "/"):
            raise SpotifyApiError("Refusing non-Spotify API URL")
        verb = method.upper()
        if verb not in ("GET", "PUT", "DELETE"):
            raise SpotifyApiError("Unsupported HTTP method")
        parsed = urlparse(url)
        target = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "User-Agent": "DotUI/1.0",
            "Connection": "keep-alive",
        }
        if verb in ("PUT", "DELETE"):
            headers["Content-Length"] = "0"
        with self._lock:
            for attempt in range(2):
                if self._conn is None:
                    self._conn = http.client.HTTPSConnection(
                        "api.spotify.com",
                        443,
                        timeout=HTTP_TIMEOUT_SEC,
                        context=self._ssl_ctx,
                    )
                try:
                    self._conn.request(verb, target, headers=headers)
                    resp = self._conn.getresponse()
                    raw = resp.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        self._close_locked()
                        raise SpotifyApiError("Spotify API response exceeded size limit")
                    resp_headers = {k.lower(): v for k, v in resp.getheaders()}
                    if resp_headers.get("connection", "").lower() == "close":
                        self._close_locked()
                    return resp.status, resp_headers, raw
                except (
                    http.client.RemoteDisconnected,
                    http.client.BadStatusLine,
                    http.client.CannotSendRequest,
                    http.client.ResponseNotReady,
                    BrokenPipeError,
                    ConnectionResetError,
                    OSError,
                ) as exc:
                    self._close_locked()
                    if attempt == 0:
                        continue
                    raise SpotifyApiError(f"Network error: {exc}") from exc
        raise SpotifyApiError("Network error: request failed")

    def get(self, url: str, access_token: str) -> tuple[int, dict[str, str], bytes]:
        return self.request("GET", url, access_token)


class SpotifyApiClient:
    """Spotify Web API client backed by SpotifyAuthManager."""

    def __init__(
        self,
        auth: SpotifyAuthManager,
        http_fn: Callable[[str, str], tuple[int, dict[str, str], bytes]] | None = None,
        http_request_fn: Callable[[str, str, str], tuple[int, dict[str, str], bytes]] | None = None,
    ) -> None:
        self._auth = auth
        self._transport = _SpotifyKeepAliveTransport() if (http_fn is None and http_request_fn is None) else None
        if http_request_fn is not None:
            self._http_request = http_request_fn
        elif http_fn is not None:
            self._http_request = lambda _method, url, token: http_fn(url, token)
        else:
            self._http_request = self._transport.request  # type: ignore[union-attr]
        self._user_id: str | None = None

    def close(self) -> None:
        if self._transport is not None:
            self._transport.close()

    def _get_user_id(self) -> str:
        if self._user_id is not None:
            return self._user_id
        try:
            me = self._get("/me")
            uid = _bound_text(me.get("id", ""), 80)
            self._user_id = uid
            return uid
        except SpotifyApiError:
            return ""

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        allow_empty: bool = False,
    ) -> Any:
        query = f"?{urlencode(params)}" if params else ""
        url = f"{API_BASE}{path}{query}"
        prev_token = ""

        for attempt in range(2):
            try:
                token = self._auth.get_access_token(
                    force_refresh=(attempt == 1),
                    failed_token=prev_token if attempt == 1 else "",
                )
            except SpotifyAuthError as exc:
                raise SpotifyApiError(str(exc)) from exc

            prev_token = token
            status, headers, raw = self._http_request(method, url, token)
            if status == 401 and attempt == 0:
                continue
            if status == 429:
                raw_retry = headers.get("retry-after", "5")
                try:
                    retry_sec = max(1, min(3600, int(str(raw_retry).strip())))
                except ValueError:
                    retry_sec = 5
                raise SpotifyApiError(f"Rate limited by Spotify — retry in {retry_sec}s")
            if status == 403:
                raise SpotifyForbiddenError("Access restricted by Spotify API")
            if status == 404:
                raise SpotifyNotFoundError("Resource not found")
            if status >= 400:
                msg = f"Spotify API error (HTTP {status})"
                try:
                    err_obj = json.loads(raw.decode("utf-8", errors="replace"))
                    if isinstance(err_obj, dict) and isinstance(err_obj.get("error"), dict):
                        detail = err_obj["error"].get("message")
                        if detail:
                            msg = _bound_text(detail, 200)
                except json.JSONDecodeError:
                    pass
                raise SpotifyApiError(msg)

            if allow_empty and (status == 204 or not raw.strip()):
                return None

            try:
                return json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError as exc:
                raise SpotifyApiError("Invalid JSON from Spotify API") from exc

        raise SpotifyApiError("Spotify authentication failed")

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        parsed = self._request("GET", path, params=params, allow_empty=False)
        if not isinstance(parsed, dict):
            raise SpotifyApiError("Unexpected Spotify API payload")
        return parsed

    def check_saved_track(self, track_uri: str) -> bool:
        uri = _validate_track_uri(track_uri)
        parsed = self._request("GET", "/me/library/contains", params={"uris": uri}, allow_empty=False)
        if isinstance(parsed, list) and len(parsed) > 0:
            return bool(parsed[0])
        return False

    def save_track(self, track_uri: str) -> None:
        uri = _validate_track_uri(track_uri)
        self._request("PUT", "/me/library", params={"uris": uri}, allow_empty=True)

    def remove_track(self, track_uri: str) -> None:
        uri = _validate_track_uri(track_uri)
        self._request("DELETE", "/me/library", params={"uris": uri}, allow_empty=True)

    def get_playlists(self, limit: int = 20, offset: int = 0) -> dict[str, Any]:
        lim = max(1, min(50, int(limit)))
        off = max(0, int(offset))
        data = self._get("/me/playlists", {"limit": lim, "offset": off})
        raw_items = data.get("items") if isinstance(data.get("items"), list) else []
        items = [p for p in (normalize_playlist(x) for x in raw_items) if p is not None]
        if off == 0:
            liked_total = 0
            try:
                liked_meta = self._get("/me/tracks", {"limit": 1, "offset": 0})
                liked_total = max(0, int(liked_meta.get("total") or 0))
            except SpotifyApiError:
                pass
            uid = self._get_user_id()
            items.insert(
                0,
                {
                    "kind": "playlist",
                    "id": "__liked__",
                    "uri": f"spotify:user:{uid}:collection" if uid else "",
                    "title": "Liked Songs",
                    "owner": "",
                    "subtitle": "",
                    "artUrl": "",
                    "itemCount": liked_total,
                    "isLiked": True,
                },
            )
        total = max(len(items), int(data.get("total") or 0))
        return {
            "items": items,
            "total": total,
            "hasMore": bool(data.get("next")),
            "nextOffset": off + len(raw_items),
        }

    def get_playlist_items(self, playlist_id: str, limit: int = 30, offset: int = 0) -> dict[str, Any]:
        if str(playlist_id or "").strip() == "__liked__":
            res = self.get_liked_tracks(limit=limit, offset=offset)
            res["restricted"] = False
            return res
        pid = _validate_id(playlist_id)
        lim = max(1, min(50, int(limit)))
        off = max(0, int(offset))
        try:
            data = self._get(f"/playlists/{pid}/items", {"limit": lim, "offset": off})
        except (SpotifyForbiddenError, SpotifyNotFoundError):
            return {"items": [], "total": 0, "hasMore": False, "nextOffset": off, "restricted": True}

        raw_items = data.get("items") if isinstance(data.get("items"), list) else []
        items: list[dict[str, Any]] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            # 2026 API uses `item`, legacy uses `track`
            media = entry.get("item") if isinstance(entry.get("item"), dict) else entry.get("track")
            norm = normalize_track(media)
            if norm is not None:
                items.append(norm)
        total = max(len(items), int(data.get("total") or 0))
        return {
            "items": items,
            "total": total,
            "hasMore": bool(data.get("next")),
            "nextOffset": off + len(raw_items),
            "restricted": False,
        }

    def get_playlist_metadata(self, playlist_id: str) -> dict[str, Any] | None:
        pid = _validate_id(playlist_id)
        try:
            data = self._get(
                f"/playlists/{pid}",
                {"fields": "id,name,uri,images,owner(display_name,id),items(total),tracks(total)"},
            )
        except SpotifyApiError:
            return None
        return normalize_playlist(data)

    def search(
        self,
        query: str,
        types: str = "track,artist,album,playlist",
        limit: int = 10,
        offset: int = 0,
    ) -> dict[str, Any]:
        q = _bound_text(query, 120)
        if not q:
            return {
                "query": "",
                "tracks": [],
                "artists": [],
                "albums": [],
                "playlists": [],
                "hasMore": {"tracks": False, "artists": False, "albums": False, "playlists": False},
            }
        # Spotify 2026 Development Mode caps search limit at 10 per page
        lim = max(1, min(10, int(limit)))
        off = max(0, int(offset))
        requested = [t.strip().lower() for t in str(types or "").split(",") if t.strip().lower() in VALID_SEARCH_TYPES]
        if not requested:
            requested = list(VALID_SEARCH_TYPES)

        data = self._get("/search", {"q": q, "type": ",".join(requested), "limit": lim, "offset": off})

        def _extract(section_key: str, normalizer: Callable[[Any], dict[str, Any] | None]) -> tuple[list[dict[str, Any]], bool]:
            sec = data.get(section_key)
            if not isinstance(sec, dict):
                return [], False
            raw = sec.get("items") if isinstance(sec.get("items"), list) else []
            out = [n for n in (normalizer(x) for x in raw) if n is not None]
            return out, bool(sec.get("next"))

        tracks, more_tracks = _extract("tracks", normalize_track)
        artists, more_artists = _extract("artists", normalize_artist)
        albums, more_albums = _extract("albums", normalize_album)
        playlists, more_playlists = _extract("playlists", normalize_playlist)
        return {
            "query": q,
            "tracks": tracks,
            "artists": artists,
            "albums": albums,
            "playlists": playlists,
            "hasMore": {
                "tracks": more_tracks,
                "artists": more_artists,
                "albums": more_albums,
                "playlists": more_playlists,
            },
            "nextOffset": off + lim,
        }

    def get_liked_tracks(self, limit: int = 30, offset: int = 0) -> dict[str, Any]:
        lim = max(1, min(50, int(limit)))
        off = max(0, int(offset))
        data = self._get("/me/tracks", {"limit": lim, "offset": off})
        raw = data.get("items") if isinstance(data.get("items"), list) else []
        items = [t for t in (normalize_track(x.get("track") if isinstance(x, dict) else None) for x in raw) if t]
        return {
            "items": items,
            "total": max(len(items), int(data.get("total") or 0)),
            "hasMore": bool(data.get("next")),
            "nextOffset": off + len(raw),
        }

    def get_recently_played(self, limit: int = 20) -> dict[str, Any]:
        lim = max(1, min(50, int(limit)))
        data = self._get("/me/player/recently-played", {"limit": lim})
        raw = data.get("items") if isinstance(data.get("items"), list) else []
        items = [t for t in (normalize_track(x.get("track") if isinstance(x, dict) else None) for x in raw) if t]
        return {"items": items, "total": len(items), "hasMore": False, "nextOffset": len(items)}

    def get_saved_albums(self, limit: int = 20, offset: int = 0) -> dict[str, Any]:
        lim = max(1, min(50, int(limit)))
        off = max(0, int(offset))
        data = self._get("/me/albums", {"limit": lim, "offset": off})
        raw = data.get("items") if isinstance(data.get("items"), list) else []
        items = [a for a in (normalize_album(x.get("album") if isinstance(x, dict) else None) for x in raw) if a]
        return {
            "items": items,
            "total": max(len(items), int(data.get("total") or 0)),
            "hasMore": bool(data.get("next")),
            "nextOffset": off + len(raw),
        }

    def get_followed_artists(self, limit: int = 20, after: str = "") -> dict[str, Any]:
        lim = max(1, min(50, int(limit)))
        params: dict[str, Any] = {"type": "artist", "limit": lim}
        if after and SPOTIFY_ID_RE.match(after.strip()):
            params["after"] = after.strip()
        data = self._get("/me/following", params)
        sec = data.get("artists") if isinstance(data.get("artists"), dict) else {}
        raw = sec.get("items") if isinstance(sec.get("items"), list) else []
        items = [a for a in (normalize_artist(x) for x in raw) if a]
        cursors = sec.get("cursors") if isinstance(sec.get("cursors"), dict) else {}
        next_after = _bound_text(cursors.get("after", ""), 64) if sec.get("next") else ""
        return {
            "items": items,
            "total": max(len(items), int(sec.get("total") or 0)),
            "hasMore": bool(sec.get("next") and next_after),
            "nextAfter": next_after,
        }

    def get_artist_detail(self, artist_id: str) -> dict[str, Any]:
        aid = _validate_id(artist_id)
        top_data = self._get(f"/artists/{aid}/top-tracks")
        raw_tracks = top_data.get("tracks") if isinstance(top_data.get("tracks"), list) else []
        tracks = [t for t in (normalize_track(x) for x in raw_tracks) if t]

        alb_data = self._get(f"/artists/{aid}/albums", {"limit": 10, "include_groups": "album,single"})
        raw_albums = alb_data.get("items") if isinstance(alb_data.get("items"), list) else []
        albums = [a for a in (normalize_album(x) for x in raw_albums) if a]
        return {"tracks": tracks, "albums": albums}

    def get_album_tracks(self, album_id: str, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        aid = _validate_id(album_id)
        lim = max(1, min(50, int(limit)))
        off = max(0, int(offset))
        data = self._get(f"/albums/{aid}/tracks", {"limit": lim, "offset": off})
        raw = data.get("items") if isinstance(data.get("items"), list) else []
        items = [t for t in (normalize_track(x) for x in raw) if t]
        return {
            "items": items,
            "total": max(len(items), int(data.get("total") or 0)),
            "hasMore": bool(data.get("next")),
            "nextOffset": off + len(raw),
        }

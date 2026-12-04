#!/usr/bin/env python3
"""Unit tests for DotUI's read-only Spotify Web API client."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import spotify_api as api  # noqa: E402


class FakeAuth:
    def __init__(self) -> None:
        self.calls: list[bool] = []

    def get_access_token(self, force_refresh: bool = False, failed_token: str = "") -> str:
        self.calls.append(force_refresh)
        return "tok_refreshed" if force_refresh else "tok_initial"


class TestSpotifyApi(unittest.TestCase):
    def test_playlists_2026_items_and_legacy_tracks_total(self) -> None:
        def fake_http(url: str, _tok: str):
            if "/me/tracks" in url:
                return 200, {}, json.dumps({"items": [], "total": 99, "next": None}).encode("utf-8")
            if url.endswith("/me"):
                return 200, {}, json.dumps({"id": "mikael"}).encode("utf-8")
            payload = {
                "items": [
                    {
                        "id": "37i9dQZF1DXcBWIGoYBM5M",
                        "uri": "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M",
                        "name": "New 2026 Playlist",
                        "owner": {"display_name": "Mikael"},
                        "items": {"total": 42},
                        "images": [{"url": "https://i.scdn.co/image/pl1"}],
                    },
                    {
                        "id": "5ABHKGoOzxkaa28ttQV9sE",
                        "uri": "spotify:playlist:5ABHKGoOzxkaa28ttQV9sE",
                        "name": "Legacy Playlist",
                        "owner": {"id": "spotify"},
                        "tracks": {"total": 12},
                        "images": [{"url": "http://insecure.invalid/bad"}],
                    },
                ],
                "total": 2,
                "next": None,
            }
            return 200, {}, json.dumps(payload).encode("utf-8")

        client = api.SpotifyApiClient(FakeAuth(), http_fn=fake_http)  # type: ignore[arg-type]
        res = client.get_playlists()
        self.assertEqual(len(res["items"]), 3)
        self.assertTrue(res["items"][0]["isLiked"])
        self.assertEqual(res["items"][0]["id"], "__liked__")
        self.assertEqual(res["items"][0]["itemCount"], 99)
        self.assertEqual(res["items"][0]["uri"], "spotify:user:mikael:collection")
        self.assertEqual(res["items"][1]["itemCount"], 42)
        self.assertEqual(res["items"][1]["artUrl"], "https://i.scdn.co/image/pl1")
        self.assertEqual(res["items"][2]["itemCount"], 12)
        self.assertEqual(res["items"][2]["artUrl"], "")

        # Pagination (offset > 0) must not duplicate Liked Songs
        page2 = client.get_playlists(offset=20)
        self.assertEqual(len(page2["items"]), 2)
        self.assertFalse(page2["items"][0].get("isLiked", False))

        # Opening __liked__ routes to /me/tracks
        liked_items = client.get_playlist_items("__liked__")
        self.assertFalse(liked_items["restricted"])
        self.assertEqual(liked_items["total"], 99)

    def test_playlist_items_2026_schema_and_403_restricted(self) -> None:
        def fake_http_ok(url: str, _tok: str):
            self.assertIn("/playlists/37i9dQZF1DXcBWIGoYBM5M/items", url)
            payload = {
                "items": [
                    {
                        "item": {
                            "id": "track1234567890",
                            "uri": "spotify:track:track1234567890",
                            "name": "Track 2026",
                            "artists": [{"name": "Artist 1"}],
                            "album": {"name": "Album 1", "images": []},
                            "duration_ms": 180000,
                        }
                    },
                    {
                        "track": {
                            "id": "track0987654321",
                            "uri": "spotify:track:track0987654321",
                            "name": "Track Legacy",
                            "artists": [{"name": "Artist 2"}],
                            "album": {"name": "Album 2", "images": []},
                            "duration_ms": 200000,
                        }
                    },
                ],
                "total": 2,
                "next": None,
            }
            return 200, {}, json.dumps(payload).encode("utf-8")

        client = api.SpotifyApiClient(FakeAuth(), http_fn=fake_http_ok)  # type: ignore[arg-type]
        res = client.get_playlist_items("37i9dQZF1DXcBWIGoYBM5M")
        self.assertFalse(res["restricted"])
        self.assertEqual([t["title"] for t in res["items"]], ["Track 2026", "Track Legacy"])

        # 403 and 404 on non-owned/editorial playlists return restricted: True instead of crashing
        client_403 = api.SpotifyApiClient(FakeAuth(), http_fn=lambda _u, _t: (403, {}, b"{}"))  # type: ignore[arg-type]
        res_403 = client_403.get_playlist_items("37i9dQZF1DXcBWIGoYBM5M")
        self.assertTrue(res_403["restricted"])
        self.assertEqual(res_403["items"], [])

        client_404 = api.SpotifyApiClient(FakeAuth(), http_fn=lambda _u, _t: (404, {}, b"{}"))  # type: ignore[arg-type]
        res_404 = client_404.get_playlist_items("37i9dQZF1DXcBWIGoYBM5M")
        self.assertTrue(res_404["restricted"])
        self.assertEqual(res_404["items"], [])
        self.assertIsNone(client_404.get_playlist_metadata("37i9dQZF1DXcBWIGoYBM5M"))

    def test_search_clamps_limit_to_10(self) -> None:
        seen_urls: list[str] = []

        def fake_http(url: str, _tok: str):
            seen_urls.append(url)
            payload = {
                "tracks": {"items": [{"id": "t1234567890", "uri": "spotify:track:t1234567890", "name": "Hit", "artists": [{"name": "Band"}], "album": {"name": "LP"}, "duration_ms": 150000}], "next": "https://api.spotify.com/v1/search?offset=10"},
                "artists": {"items": [{"id": "a1234567890", "uri": "spotify:artist:a1234567890", "name": "Band", "genres": ["rock"], "images": []}], "next": None},
                "albums": {"items": [], "next": None},
                "playlists": {"items": [], "next": None},
            }
            return 200, {}, json.dumps(payload).encode("utf-8")

        client = api.SpotifyApiClient(FakeAuth(), http_fn=fake_http)  # type: ignore[arg-type]
        res = client.search("Band", limit=50)
        qs = parse_qs(urlparse(seen_urls[0]).query)
        self.assertEqual(qs["limit"], ["10"])
        self.assertEqual(len(res["tracks"]), 1)
        self.assertTrue(res["hasMore"]["tracks"])
        self.assertEqual(len(res["artists"]), 1)

    def test_401_retries_once_with_refresh_and_429_reports_retry(self) -> None:
        fake_auth = FakeAuth()
        attempts = {"n": 0}

        def fake_http(_url: str, tok: str):
            attempts["n"] += 1
            if attempts["n"] == 1:
                self.assertEqual(tok, "tok_initial")
                return 401, {}, b"{}"
            self.assertEqual(tok, "tok_refreshed")
            return 200, {}, json.dumps({"items": [], "total": 0, "next": None}).encode("utf-8")

        client = api.SpotifyApiClient(fake_auth, http_fn=fake_http)  # type: ignore[arg-type]
        client.get_liked_tracks()
        self.assertEqual(fake_auth.calls, [False, True])

        client_429 = api.SpotifyApiClient(FakeAuth(), http_fn=lambda _u, _t: (429, {"retry-after": "7"}, b"{}"))  # type: ignore[arg-type]
        with self.assertRaises(api.SpotifyApiError) as ctx:
            client_429.get_liked_tracks()
        self.assertIn("7s", str(ctx.exception))

    def test_invalid_spotify_id_rejected(self) -> None:
        client = api.SpotifyApiClient(FakeAuth(), http_fn=lambda _u, _t: (200, {}, b"{}"))  # type: ignore[arg-type]
        with self.assertRaises(api.SpotifyApiError):
            client.get_playlist_items("../evil/path")

    def test_library_saved_track_check_save_and_remove_2026_endpoints(self) -> None:
        calls: list[tuple[str, str]] = []

        def fake_req(method: str, url: str, _tok: str):
            calls.append((method, url))
            if method == "GET" and "/me/library/contains" in url:
                return 200, {}, b"[true]"
            return 204, {}, b""

        client = api.SpotifyApiClient(FakeAuth(), http_request_fn=fake_req)  # type: ignore[arg-type]
        uri = "spotify:track:2JRo0gjbX4GrCqBYdRohoo"
        self.assertTrue(client.check_saved_track(uri))
        client.save_track(uri)
        client.remove_track(uri)

        self.assertEqual([m for m, _ in calls], ["GET", "PUT", "DELETE"])
        self.assertIn("/v1/me/library/contains?uris=spotify%3Atrack%3A2JRo0gjbX4GrCqBYdRohoo", calls[0][1])
        self.assertIn("/v1/me/library?uris=spotify%3Atrack%3A2JRo0gjbX4GrCqBYdRohoo", calls[1][1])
        self.assertIn("/v1/me/library?uris=spotify%3Atrack%3A2JRo0gjbX4GrCqBYdRohoo", calls[2][1])

        with self.assertRaises(api.SpotifyApiError):
            client.save_track("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M")

    def test_sanitize_https_url_and_retry_after_clamping(self) -> None:
        self.assertEqual(api._sanitize_https_url("https://i.scdn.co/image/abc"), "https://i.scdn.co/image/abc")
        self.assertEqual(api._sanitize_https_url("https://127.0.0.1/img.png"), "")
        self.assertEqual(api._sanitize_https_url("https://[::1]/img.png"), "")
        self.assertEqual(api._sanitize_https_url("https://localhost/img.png"), "")
        self.assertEqual(api._sanitize_https_url("https://user:pass@i.scdn.co/img.png"), "")

        client_429 = api.SpotifyApiClient(
            FakeAuth(),
            http_fn=lambda _u, _t: (429, {"retry-after": "malicious\r\nheader"}, b"{}"),  # type: ignore[arg-type]
        )
        with self.assertRaises(api.SpotifyApiError) as ctx:
            client_429.get_liked_tracks()
        self.assertIn("5s", str(ctx.exception))
        self.assertNotIn("malicious", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

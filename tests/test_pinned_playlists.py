#!/usr/bin/env python3
"""Unit tests for local pinned playlists storage, parser, and bridge actions."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import dotui_bridge as bridge  # noqa: E402
import pinned_playlists as pinned  # noqa: E402


class TestPinnedPlaylists(unittest.TestCase):
    def test_parse_playlist_input_formats(self) -> None:
        pid = "37i9dQZF1DXcBWIGoYBM5M"
        self.assertEqual(
            pinned.parse_playlist_input(f"https://open.spotify.com/playlist/{pid}?si=abc123"),
            (pid, f"spotify:playlist:{pid}"),
        )
        self.assertEqual(
            pinned.parse_playlist_input(f"https://open.spotify.com/intl-sv/playlist/{pid}/"),
            (pid, f"spotify:playlist:{pid}"),
        )
        self.assertEqual(
            pinned.parse_playlist_input(f"spotify:playlist:{pid}"),
            (pid, f"spotify:playlist:{pid}"),
        )
        self.assertEqual(
            pinned.parse_playlist_input(pid),
            (pid, f"spotify:playlist:{pid}"),
        )
        self.assertIsNone(pinned.parse_playlist_input("https://open.spotify.com/track/37i9dQZF1DXcBWIGoYBM5M"))
        self.assertIsNone(pinned.parse_playlist_input("https://evil.example/playlist/37i9dQZF1DXcBWIGoYBM5M"))
        self.assertIsNone(pinned.parse_playlist_input("spotify:track:37i9dQZF1DXcBWIGoYBM5M"))
        self.assertIsNone(pinned.parse_playlist_input("short"))

    def test_store_add_dedupe_remove_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "pinned.json"
            store = pinned.PinnedPlaylistsStore(path=p)
            self.assertEqual(store.list_items(), [])

            entry = store.add(
                "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=xyz",
                title="Discover Weekly",
                owner="Spotify",
            )
            self.assertEqual(entry["id"], "37i9dQZF1DXcBWIGoYBM5M")
            self.assertEqual(entry["uri"], "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M")
            self.assertTrue(entry["isPinned"])
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

            # Re-pinning same ID deduplicates and updates title
            store.add("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M", title="My Discover Weekly")
            items = store.list_items()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["title"], "My Discover Weekly")

            # Reload from disk
            store2 = pinned.PinnedPlaylistsStore(path=p)
            self.assertEqual(len(store2.list_items()), 1)
            self.assertEqual(store2.list_items()[0]["title"], "My Discover Weekly")

            # Remove
            self.assertTrue(store2.remove("37i9dQZF1DXcBWIGoYBM5M"))
            self.assertFalse(store2.remove("37i9dQZF1DXcBWIGoYBM5M"))
            self.assertEqual(store2.list_items(), [])

    def test_bridge_pin_and_unpin_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            events: list[dict] = []
            b = bridge.DotuiBridge(emit=lambda ev: events.append(ev))
            b._pinned = pinned.PinnedPlaylistsStore(path=Path(tmp) / "pinned.json")
            b._api.get_playlist_metadata = lambda _pid: None  # type: ignore[method-assign]

            b._run_pin_playlist({"input": "not-a-playlist", "title": ""})
            self.assertEqual(events[-1]["event"], "pin_result")
            self.assertFalse(events[-1]["ok"])

            b._run_pin_playlist({
                "input": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                "title": "Chill Mix",
            })
            self.assertEqual(events[-1], {"event": "pin_result", "ok": True, "error": ""})
            self.assertEqual(events[-2]["event"], "pinned_playlists")
            self.assertEqual(events[-2]["data"]["items"][0]["title"], "Chill Mix")

            b.handle_action({"action": "unpin_playlist", "playlistId": "37i9dQZF1DXcBWIGoYBM5M"})
            self.assertEqual(events[-1], {"event": "pinned_playlists", "data": {"items": []}})
            b._web_pool.shutdown(wait=False)

    def test_rejects_symlinked_pinned_dir_and_relative_xdg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / "shared"
            shared.mkdir(mode=0o755)
            os.chmod(shared, 0o755)
            xdg = Path(tmp) / "xdg"
            xdg.mkdir(mode=0o755)
            (xdg / "dotui").symlink_to(shared)

            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}):
                store = pinned.PinnedPlaylistsStore()
                with self.assertRaises(PermissionError):
                    store.add("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M", title="Test")
                self.assertEqual(store.list_items(), [])

            self.assertEqual(stat.S_IMODE(os.stat(shared).st_mode), 0o755)
            self.assertFalse((shared / "pinned.json").exists())

            # Bridge unpin_playlist handles OSError without crashing
            events: list[dict] = []
            b = bridge.DotuiBridge(emit=lambda ev: events.append(ev))
            b._pinned = store
            b._pinned._items = [{"id": "37i9dQZF1DXcBWIGoYBM5M", "title": "Test"}]
            b.handle_action({"action": "unpin_playlist", "playlistId": "37i9dQZF1DXcBWIGoYBM5M"})
            self.assertEqual(events[-1]["event"], "pinned_playlists")
            self.assertEqual(stat.S_IMODE(os.stat(shared).st_mode), 0o755)
            b._web_pool.shutdown(wait=False)

        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative/dir"}):
            self.assertEqual(pinned.pinned_file_path(), Path.home() / ".config" / "dotui" / "pinned.json")


if __name__ == "__main__":
    unittest.main()

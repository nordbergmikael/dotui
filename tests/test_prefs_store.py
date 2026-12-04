#!/usr/bin/env python3
"""Unit tests for DotUI's local UI preferences store and bridge action."""

from __future__ import annotations

import json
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
import prefs_store as prefs  # noqa: E402


class TestPrefsStore(unittest.TestCase):
    def test_sanitize_prefs_validates_and_clamps(self) -> None:
        clean = prefs.sanitize_prefs({
            "visualizerMode": "OFF",
            "barVisualizer": 0,
            "barTrackPeek": True,
            "ambientGlow": False,
            "showAudioFormat": 1,
            "pauseOnLock": 1,
            "volumeStep": 99,
            "unknownKey": "ignored",
        })
        self.assertEqual(clean, {
            "visualizerMode": "off",
            "barVisualizer": False,
            "barTrackPeek": True,
            "ambientGlow": False,
            "showAudioFormat": True,
            "pauseOnLock": True,
            "volumeStep": 20,
        })
        self.assertEqual(prefs.sanitize_prefs({"volumeStep": 0})["volumeStep"], 1)
        self.assertEqual(prefs.sanitize_prefs({"visualizerMode": "weird"})["visualizerMode"], "bars")

    def test_store_persistence_permissions_and_bridge_action(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "prefs.json"
            store = prefs.PrefsStore(path=p)
            self.assertEqual(store.get_all(), {})

            updated = store.update({"barTrackPeek": False, "volumeStep": 10})
            self.assertEqual(updated, {"barTrackPeek": False, "volumeStep": 10})
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

            reloaded = prefs.PrefsStore(path=p)
            self.assertEqual(reloaded.get_all(), {"barTrackPeek": False, "volumeStep": 10})

            events: list[dict] = []
            b = bridge.DotuiBridge(emit=lambda ev: events.append(ev))
            b._prefs = reloaded
            b.handle_action({"action": "save_prefs", "prefs": {"ambientGlow": False}})
            self.assertEqual(
                events[-1],
                {"event": "prefs", "data": {"barTrackPeek": False, "volumeStep": 10, "ambientGlow": False}},
            )
            b._web_pool.shutdown(wait=False)

    def test_rejects_symlinked_prefs_directory_without_changing_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / "shared"
            shared.mkdir(mode=0o755)
            os.chmod(shared, 0o755)
            xdg = Path(tmp) / "xdg"
            xdg.mkdir(mode=0o755)
            (xdg / "dotui").symlink_to(shared)

            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}):
                store = prefs.PrefsStore()
                with self.assertRaises(PermissionError):
                    store.update({"volumeStep": 10})

            self.assertEqual(stat.S_IMODE(os.stat(shared).st_mode), 0o755)
            self.assertFalse((shared / "prefs.json").exists())
            self.assertEqual(store.get_all(), {})

    def test_rejects_symlinked_xdg_config_home_without_changing_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / "shared"
            shared.mkdir(mode=0o755)
            os.chmod(shared, 0o755)
            xdg_link = Path(tmp) / "xdg_link"
            xdg_link.symlink_to(shared)

            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg_link)}):
                store = prefs.PrefsStore()
                with self.assertRaises(PermissionError):
                    store.update({"volumeStep": 10})

            self.assertEqual(stat.S_IMODE(os.stat(shared).st_mode), 0o755)
            self.assertFalse((shared / "dotui").exists())

    def test_rejects_shared_system_or_non_private_custom_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp"}):
                store = prefs.PrefsStore()
                with self.assertRaises(PermissionError):
                    store.update({"volumeStep": 10})

            with self.assertRaises(PermissionError):
                prefs.PrefsStore(path=Path("/tmp/prefs.json")).update({"volumeStep": 10})

            shared = Path(tmp) / "shared"
            shared.mkdir(mode=0o755)
            os.chmod(shared, 0o755)
            with self.assertRaises(PermissionError):
                prefs.PrefsStore(path=shared / "prefs.json").update({"volumeStep": 10})
            self.assertEqual(stat.S_IMODE(os.stat(shared).st_mode), 0o755)
            self.assertFalse((shared / "prefs.json").exists())

            traversal = Path(tmp) / "xdg" / ".." / "dotui" / "prefs.json"
            with self.assertRaises(PermissionError):
                prefs.PrefsStore(path=traversal).update({"volumeStep": 10})

    def test_rejects_symlinked_prefs_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "dotui"
            app_dir.mkdir(mode=0o700)
            target = Path(tmp) / "outside.json"
            target.write_text(json.dumps({"volumeStep": 15}), encoding="utf-8")
            (app_dir / "prefs.json").symlink_to(target)

            store = prefs.PrefsStore(path=app_dir / "prefs.json")
            self.assertEqual(store.get_all(), {})
            with self.assertRaises(PermissionError):
                store.update({"volumeStep": 10})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"volumeStep": 15})

    def test_valid_xdg_config_home_creates_and_tightens_dotui_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            xdg.mkdir(mode=0o755)
            os.chmod(xdg, 0o755)

            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}):
                store = prefs.PrefsStore()
                updated = store.update({"volumeStep": 12})
                self.assertEqual(updated, {"volumeStep": 12})

            self.assertEqual(stat.S_IMODE(os.stat(xdg).st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(os.stat(xdg / "dotui").st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(xdg / "dotui" / "prefs.json").st_mode), 0o600)

            # Pre-existing real user-owned dotui dir with 0755 is tightened to 0700
            os.chmod(xdg / "dotui", 0o755)
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}):
                store2 = prefs.PrefsStore()
                store2.update({"ambientGlow": False})
            self.assertEqual(stat.S_IMODE(os.stat(xdg).st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(os.stat(xdg / "dotui").st_mode), 0o700)

    def test_relative_xdg_config_home_falls_back_to_home_config(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative/path"}):
            self.assertEqual(prefs.prefs_file_path(), Path.home() / ".config" / "dotui" / "prefs.json")

    def test_bridge_save_prefs_handles_rejected_directory_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / "shared"
            shared.mkdir(mode=0o755)
            os.chmod(shared, 0o755)
            xdg = Path(tmp) / "xdg"
            xdg.mkdir(mode=0o755)
            (xdg / "dotui").symlink_to(shared)

            events: list[dict] = []
            b = bridge.DotuiBridge(emit=lambda ev: events.append(ev))
            b._prefs = prefs.PrefsStore(path=xdg / "dotui" / "prefs.json")
            b.handle_action({"action": "save_prefs", "prefs": {"ambientGlow": False}})
            self.assertEqual(events[-1], {"event": "prefs", "data": {}})
            self.assertEqual(stat.S_IMODE(os.stat(shared).st_mode), 0o755)
            b._web_pool.shutdown(wait=False)


if __name__ == "__main__":
    unittest.main()

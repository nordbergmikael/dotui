#!/usr/bin/env python3
"""Unit tests for DotUI's local UI preferences store and bridge action."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()

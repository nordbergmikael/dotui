#!/usr/bin/env python3
"""Local UI preferences storage for DotUI (~/.config/dotui/prefs.json).

Zero external dependencies. Persists user toggles from DotUI's in-panel
Settings view with strict type/range validation and 0600 permissions.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from safe_fs import (
    APP_DIR_NAME,
    atomic_write_json,
    read_json_nofollow,
    xdg_base_dir,
)

PREFS_FILENAME = "prefs.json"


def config_base_dir() -> Path:
    return xdg_base_dir("XDG_CONFIG_HOME", ".config")


def prefs_file_path() -> Path:
    return config_base_dir() / APP_DIR_NAME / PREFS_FILENAME


def sanitize_prefs(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    if "visualizerMode" in raw:
        vm = str(raw["visualizerMode"] or "").strip().lower()
        out["visualizerMode"] = "off" if vm == "off" else "bars"
    for key in ("barVisualizer", "barTrackPeek", "ambientGlow", "showAudioFormat", "pauseOnLock"):
        if key in raw:
            out[key] = bool(raw[key])
    if "volumeStep" in raw:
        try:
            step = int(round(float(raw["volumeStep"])))
        except (TypeError, ValueError):
            step = 5
        out["volumeStep"] = max(1, min(20, step))
    return out


def _atomic_write_json(path: Path, payload: Any, file_mode: int = 0o600, dir_mode: int = 0o700) -> None:
    atomic_write_json(path, payload, file_mode=file_mode, dir_mode=dir_mode, tmp_prefix=".prefs-")


class PrefsStore:
    """Thread-safe persistent store for DotUI's in-panel UI preferences."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else prefs_file_path()
        self._lock = threading.Lock()
        self._prefs: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        raw = read_json_nofollow(self._path)
        if raw is None:
            return
        self._prefs = sanitize_prefs(raw)

    def get_all(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._prefs)

    def update(self, patch: Any) -> dict[str, Any]:
        clean = sanitize_prefs(patch)
        with self._lock:
            if clean:
                next_prefs = dict(self._prefs)
                next_prefs.update(clean)
                _atomic_write_json(self._path, next_prefs)
                self._prefs = next_prefs
            return dict(self._prefs)

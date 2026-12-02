#!/usr/bin/env python3
"""Local UI preferences storage for DotUI (~/.config/dotui/prefs.json).

Zero external dependencies. Persists user toggles from DotUI's in-panel
Settings view with strict type/range validation and 0600 permissions.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any


def prefs_file_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "dotui" / "prefs.json"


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
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, dir_mode)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=".prefs-", suffix=".tmp", dir=str(path.parent))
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


class PrefsStore:
    """Thread-safe persistent store for DotUI's in-panel UI preferences."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or prefs_file_path()
        self._lock = threading.Lock()
        self._prefs: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self._prefs = sanitize_prefs(raw)

    def get_all(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._prefs)

    def update(self, patch: Any) -> dict[str, Any]:
        clean = sanitize_prefs(patch)
        with self._lock:
            if clean:
                self._prefs.update(clean)
                _atomic_write_json(self._path, self._prefs)
            return dict(self._prefs)

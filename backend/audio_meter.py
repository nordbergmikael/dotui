#!/usr/bin/env python3
"""Real-time PipeWire audio analyzer for DotUI (spectrum bars, stereo VU, mini-EQ, format).

Captures raw stereo f32le PCM directly from Soloist's PipeWire stream node
(`--target spotify`) ONLY while enabled and music is playing. Immediately
terminates `pw-cat` when paused or disabled (0% idle CPU).

Uses numpy FFT when installed, with a pure-Python stdlib Goertzel/RMS fallback.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

_np_mod: Any = None
_np_checked = False


def _get_numpy() -> Any:
    global _np_mod, _np_checked
    if not _np_checked:
        _np_checked = True
        try:
            import numpy as _np  # type: ignore

            _np_mod = _np
        except ImportError:
            _np_mod = None
    return _np_mod

SAMPLE_RATE = 44100
CHANNELS = 2
BYTES_PER_FRAME = CHANNELS * 4  # f32le stereo = 8 bytes/frame
DB_FLOOR = -54.0


def format_audio_label(rate: int, fmt: str, channels: int = 2) -> str:
    if rate <= 0:
        return ""
    khz = rate / 1000.0
    rate_str = f"{khz:.1f} kHz" if (rate % 1000) else f"{int(khz)} kHz"
    clean_fmt = (fmt or "").upper().replace("LE", "").replace("BE", "").strip()
    if clean_fmt:
        return f"{rate_str} · {clean_fmt}"
    return rate_str


def parse_pipewire_format_dump(nodes: Any, target_name: str = "spotify") -> dict[str, Any] | None:
    if not isinstance(nodes, list):
        return None
    target_lower = target_name.strip().lower()
    for node in nodes:
        if not isinstance(node, dict):
            continue
        info = node.get("info")
        if not isinstance(info, dict):
            continue
        props = info.get("props")
        if not isinstance(props, dict):
            continue
        node_name = str(props.get("node.name", "") or "").lower()
        app_name = str(props.get("application.name", "") or "").lower()
        if node_name != target_lower and app_name != target_lower:
            continue

        params = info.get("params") if isinstance(info.get("params"), dict) else {}
        formats = params.get("Format") if isinstance(params.get("Format"), list) else []
        rate = 0
        fmt = ""
        channels = 2
        for entry in formats:
            if not isinstance(entry, dict):
                continue
            if entry.get("mediaType") == "audio":
                rate = int(entry.get("rate") or 0)
                fmt = str(entry.get("format") or "")
                channels = int(entry.get("channels") or 2)
                if rate > 0:
                    break
        if rate <= 0:
            node_rate = str(props.get("node.rate", "") or "")
            if "/" in node_rate:
                try:
                    rate = int(node_rate.split("/", 1)[1])
                except ValueError:
                    rate = 0
        if rate > 0:
            return {
                "rate": rate,
                "format": fmt,
                "channels": channels,
                "label": format_audio_label(rate, fmt, channels),
            }
    return None


def query_pipewire_format(target_name: str = "spotify") -> dict[str, Any] | None:
    pw_dump = shutil.which("pw-dump")
    if not pw_dump:
        return None
    try:
        proc = subprocess.run(
            [pw_dump, "Node"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        return parse_pipewire_format_dump(json.loads(proc.stdout), target_name=target_name)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None


def _amp_to_norm(amp: float) -> float:
    if amp <= 1e-6:
        return 0.0
    db = 20.0 * math.log10(amp)
    return max(0.0, min(1.0, (db - DB_FLOOR) / (-DB_FLOOR)))


class AudioAnalyzer:
    """Computes smoothed 20-band log spectrum, peak-hold caps, 4-bar mini-EQ, and stereo VU."""

    def __init__(self, num_bars: int = 20, sample_rate: int = SAMPLE_RATE) -> None:
        self.num_bars = num_bars
        self.sample_rate = sample_rate
        # Log-spaced band edges from 45 Hz to 16 kHz
        f_min, f_max = 45.0, 16000.0
        self._edges = [
            f_min * ((f_max / f_min) ** (i / num_bars))
            for i in range(num_bars + 1)
        ]
        self._centers = [
            math.sqrt(self._edges[i] * self._edges[i + 1])
            for i in range(num_bars)
        ]
        self.reset()

    def reset(self) -> dict[str, Any]:
        self._bars = [0.0] * self.num_bars
        self._peaks = [0.0] * self.num_bars
        self._vu_l = 0.0
        self._vu_r = 0.0
        self._vu_peak_l = 0.0
        self._vu_peak_r = 0.0
        return self._snapshot(False, False)

    def _snapshot(self, clip_l: bool, clip_r: bool) -> dict[str, Any]:
        mini = []
        group = max(1, self.num_bars // 4)
        for i in range(4):
            seg = self._bars[i * group : (i + 1) * group]
            val = max(seg) if seg else 0.0
            mini.append(round(val, 3))
        return {
            "bars": [round(v, 3) for v in self._bars],
            "peaks": [round(v, 3) for v in self._peaks],
            "mini": mini,
            "vuL": round(self._vu_l, 3),
            "vuR": round(self._vu_r, 3),
            "vuPeakL": round(self._vu_peak_l, 3),
            "vuPeakR": round(self._vu_peak_r, 3),
            "clipL": bool(clip_l),
            "clipR": bool(clip_r),
        }

    def _compute_raw_numpy(self, pcm_bytes: bytes) -> tuple[float, float, bool, bool, list[float]]:
        np = _get_numpy()
        samples = np.frombuffer(pcm_bytes, dtype="<f4")
        n_frames = len(samples) // 2
        if n_frames < 16:
            return 0.0, 0.0, False, False, [0.0] * self.num_bars
        stereo = samples[: n_frames * 2].reshape(n_frames, 2)
        left = stereo[:, 0]
        right = stereo[:, 1]

        rms_l = float(np.sqrt(np.mean(left * left)))
        rms_r = float(np.sqrt(np.mean(right * right)))
        clip_l = bool(float(np.max(np.abs(left))) >= 0.98)
        clip_r = bool(float(np.max(np.abs(right))) >= 0.98)

        mono = (left + right) * 0.5
        window = np.hanning(n_frames)
        spectrum = np.abs(np.fft.rfft(mono * window)) / (n_frames * 0.5)
        freqs = np.fft.rfftfreq(n_frames, d=1.0 / self.sample_rate)

        raw_bars: list[float] = []
        for i in range(self.num_bars):
            lo, hi = self._edges[i], self._edges[i + 1]
            mask = (freqs >= lo) & (freqs < hi)
            if np.any(mask):
                mag = float(np.sqrt(np.mean(spectrum[mask] ** 2)))
            else:
                idx = int(np.argmin(np.abs(freqs - self._centers[i])))
                mag = float(spectrum[idx])
            # Gentle perceptual high-frequency tilt so treble is visible alongside bass
            tilt = 1.0 + (i / max(1, self.num_bars - 1)) * 1.4
            raw_bars.append(_amp_to_norm(mag * tilt * 2.2))
        return _amp_to_norm(rms_l), _amp_to_norm(rms_r), clip_l, clip_r, raw_bars

    def _compute_raw_stdlib(self, pcm_bytes: bytes) -> tuple[float, float, bool, bool, list[float]]:
        n_frames = len(pcm_bytes) // BYTES_PER_FRAME
        if n_frames < 16:
            return 0.0, 0.0, False, False, [0.0] * self.num_bars
        floats = struct.unpack(f"<{n_frames * 2}f", pcm_bytes[: n_frames * BYTES_PER_FRAME])
        sum_l = 0.0
        sum_r = 0.0
        max_l = 0.0
        max_r = 0.0
        mono: list[float] = []
        step = max(1, n_frames // 256)
        for i in range(0, n_frames * 2, 2):
            l_val = floats[i]
            r_val = floats[i + 1]
            sum_l += l_val * l_val
            sum_r += r_val * r_val
            al = abs(l_val)
            ar = abs(r_val)
            if al > max_l:
                max_l = al
            if ar > max_r:
                max_r = ar
            if ((i // 2) % step) == 0:
                mono.append(0.5 * (l_val + r_val))

        rms_l = math.sqrt(sum_l / n_frames)
        rms_r = math.sqrt(sum_r / n_frames)
        eff_rate = self.sample_rate / step
        m_len = len(mono)

        raw_bars: list[float] = []
        for idx, fc in enumerate(self._centers):
            if fc >= eff_rate * 0.49 or m_len < 8:
                raw_bars.append(0.0)
                continue
            omega = 2.0 * math.pi * fc / eff_rate
            coeff = 2.0 * math.cos(omega)
            s_prev = 0.0
            s_prev2 = 0.0
            for x in mono:
                s = x + coeff * s_prev - s_prev2
                s_prev2 = s_prev
                s_prev = s
            power = max(0.0, s_prev2 * s_prev2 + s_prev * s_prev - coeff * s_prev * s_prev2)
            mag = (2.0 * math.sqrt(power)) / m_len
            tilt = 1.0 + (idx / max(1, self.num_bars - 1)) * 1.4
            raw_bars.append(_amp_to_norm(mag * tilt * 2.2))
        return _amp_to_norm(rms_l), _amp_to_norm(rms_r), max_l >= 0.98, max_r >= 0.98, raw_bars

    def process_pcm(self, pcm_bytes: bytes, dt: float = 0.04, force_stdlib: bool = False) -> dict[str, Any]:
        if not force_stdlib and _get_numpy() is not None:
            vu_l, vu_r, clip_l, clip_r, raw_bars = self._compute_raw_numpy(pcm_bytes)
        else:
            vu_l, vu_r, clip_l, clip_r, raw_bars = self._compute_raw_stdlib(pcm_bytes)

        # Smooth VU levels (fast attack, smooth decay) + peak-hold
        vu_decay = max(0.01, dt * 2.4)
        vu_peak_decay = max(0.005, dt * 0.6)
        self._vu_l = max(vu_l, self._vu_l - vu_decay) if vu_l < self._vu_l else (0.35 * self._vu_l + 0.65 * vu_l)
        self._vu_r = max(vu_r, self._vu_r - vu_decay) if vu_r < self._vu_r else (0.35 * self._vu_r + 0.65 * vu_r)
        self._vu_peak_l = max(self._vu_l, self._vu_peak_l - vu_peak_decay)
        self._vu_peak_r = max(self._vu_r, self._vu_peak_r - vu_peak_decay)

        # Smooth spectrum bars + falling peak-hold caps
        bar_decay = max(0.01, dt * 3.0)
        peak_decay = max(0.005, dt * 0.75)
        for i in range(self.num_bars):
            target = raw_bars[i]
            cur = self._bars[i]
            if target >= cur:
                cur = 0.4 * cur + 0.6 * target
            else:
                cur = max(target, cur - bar_decay)
            self._bars[i] = max(0.0, min(1.0, cur))
            self._peaks[i] = max(self._bars[i], self._peaks[i] - peak_decay)

        return self._snapshot(clip_l, clip_r)


class PipeWireAudioMeter:
    """Supervises pw-cat capture ONLY when enabled, with adaptive FPS and zero idle CPU."""

    def __init__(
        self,
        emit_meter: Callable[[dict[str, Any]], None],
        emit_format: Callable[[dict[str, Any]], None],
        target: str = "spotify",
    ) -> None:
        self._emit_meter = emit_meter
        self._emit_format = emit_format
        self._target = target
        self._lock = threading.Lock()
        self._enabled = False
        self._high_rate = False
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._proc: subprocess.Popen[bytes] | None = None
        self._analyzer = AudioAnalyzer()
        self._thread: threading.Thread | None = None

    def configure(self, enabled: bool, high_rate: bool) -> None:
        with self._lock:
            was_enabled = self._enabled
            was_high = self._high_rate
            self._enabled = bool(enabled)
            self._high_rate = bool(high_rate)
            if self._enabled and (self._thread is None or not self._thread.is_alive()):
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, daemon=True)
                self._thread.start()
            if (was_enabled and not self._enabled) or (self._enabled and was_high != self._high_rate and self._native_binary() is not None):
                self._terminate_proc_locked()
        self._wake.set()
        if was_enabled and not enabled:
            self._emit_meter(self._analyzer.reset())

    @staticmethod
    def _native_binary() -> Path | None:
        candidate = Path(__file__).resolve().with_name("dotui-meter")
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
        return None

    def _terminate_proc_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=0.5)
            except subprocess.SubprocessError:
                try:
                    proc.kill()
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            self._enabled = False
            self._terminate_proc_locked()
            thread = self._thread
        self._wake.set()
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)

    def _run_native_once(self, native_bin: Path, high_rate: bool) -> None:
        cmd = [str(native_bin), "--target", self._target, "--fps", "25" if high_rate else "12"]
        if not high_rate:
            cmd.append("--mini-only")
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except OSError:
            self._wake.wait(2.0)
            return

        with self._lock:
            if not self._enabled or self._stop.is_set() or self._high_rate != high_rate:
                try:
                    proc.terminate()
                except OSError:
                    pass
                return
            self._proc = proc  # type: ignore[assignment]

        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._stop.is_set():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ev = msg.get("event")
                data = msg.get("data")
                if ev == "audio_meter" and isinstance(data, dict):
                    self._emit_meter(data)
                elif ev == "audio_format" and isinstance(data, dict):
                    self._emit_format(data)
        except OSError:
            pass
        finally:
            with self._lock:
                if self._proc is proc:
                    self._terminate_proc_locked()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            with self._lock:
                enabled = self._enabled
                high_rate = self._high_rate
            if not enabled:
                self._wake.wait(1.0)
                continue

            fmt = query_pipewire_format(self._target)
            if fmt:
                self._emit_format(fmt)

            native_bin = self._native_binary()
            if native_bin is not None:
                self._run_native_once(native_bin, high_rate)
                if not self._stop.is_set():
                    with self._lock:
                        still_enabled = self._enabled
                        mode_changed = self._high_rate != high_rate
                    if still_enabled and not mode_changed:
                        self._wake.wait(1.0)
                continue

            pw_cat = shutil.which("pw-cat")
            if not pw_cat:
                self._wake.wait(2.0)
                continue

            cmd = [
                pw_cat,
                "-r",
                "--raw",
                "--target",
                self._target,
                "--format",
                "f32",
                "--rate",
                str(SAMPLE_RATE),
                "--channels",
                str(CHANNELS),
                "-P",
                "{ node.name=dotui-meter node.passive=true }",
                "-",
            ]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                self._wake.wait(2.0)
                continue

            with self._lock:
                if not self._enabled or self._stop.is_set():
                    try:
                        proc.terminate()
                    except OSError:
                        pass
                    continue
                self._proc = proc

            try:
                assert proc.stdout is not None
                while not self._stop.is_set():
                    with self._lock:
                        if not self._enabled:
                            break
                        fps = 25 if self._high_rate else 12
                    chunk_frames = max(256, SAMPLE_RATE // fps)
                    chunk_bytes = chunk_frames * BYTES_PER_FRAME
                    data = proc.stdout.read(chunk_bytes)
                    if not data or len(data) < BYTES_PER_FRAME * 16:
                        break
                    frame = self._analyzer.process_pcm(data, dt=1.0 / fps)
                    self._emit_meter(frame)
            except OSError:
                pass
            finally:
                with self._lock:
                    if self._proc is proc:
                        self._terminate_proc_locked()

            if not self._stop.is_set():
                with self._lock:
                    still_enabled = self._enabled
                if still_enabled:
                    self._wake.wait(1.0)

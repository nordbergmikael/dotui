#!/usr/bin/env python3
"""Real-time PipeWire audio analyzer for DotUI (20-band spectrum bars, 4-bar mini-EQ, format).

Uses the compiled native C binary (`backend/dotui-meter`) when present, switching
between 25 FPS full bars and 12 FPS mini-only live over stdin without restarting
the process. Falls back to `pw-cat` + numpy/stdlib FFT if `dotui-meter` is absent.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shlex
import shutil
import stat
import struct
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from safe_fs import (
    APP_DIR_NAME,
    atomic_write_bytes_in_dir_fd,
    open_validated_app_dir,
    xdg_base_dir,
)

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
    """Computes smoothed 20-band log spectrum, peak-hold caps, and 4-bar mini-EQ."""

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
        self._tilts = [
            1.0 + (i / max(1, num_bars - 1)) * 1.4
            for i in range(num_bars)
        ]
        self._np_cache_key: tuple[int, int] | None = None
        self._np_window: Any = None
        self._np_bins: list[tuple[int, int]] = []
        self.reset()

    def reset(self) -> dict[str, Any]:
        self._bars = [0.0] * self.num_bars
        self._peaks = [0.0] * self.num_bars
        return self._snapshot()

    def _snapshot(self) -> dict[str, Any]:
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
        }

    def _ensure_numpy_tables(self, np: Any, n_frames: int) -> None:
        key = (n_frames, self.sample_rate)
        if self._np_cache_key == key:
            return
        self._np_cache_key = key
        self._np_window = np.hanning(n_frames).astype(np.float32)
        freqs = np.fft.rfftfreq(n_frames, d=1.0 / self.sample_rate)
        max_bin = len(freqs)
        bins: list[tuple[int, int]] = []
        for i in range(self.num_bars):
            lo = int(np.searchsorted(freqs, self._edges[i], side="left"))
            hi = int(np.searchsorted(freqs, self._edges[i + 1], side="left"))
            lo = max(1, min(lo, max_bin - 1))
            if hi <= lo:
                hi = min(max_bin, lo + 1)
            bins.append((lo, hi))
        self._np_bins = bins

    def _compute_raw_numpy(self, pcm_bytes: bytes) -> list[float]:
        np = _get_numpy()
        samples = np.frombuffer(pcm_bytes, dtype="<f4")
        n_frames = len(samples) // 2
        if n_frames < 16:
            return [0.0] * self.num_bars
        stereo = samples[: n_frames * 2].reshape(n_frames, 2)
        mono = (stereo[:, 0] + stereo[:, 1]) * 0.5
        if float(np.max(np.abs(mono))) < 1e-5:
            return [0.0] * self.num_bars

        self._ensure_numpy_tables(np, n_frames)
        fft_out = np.fft.rfft(mono * self._np_window)
        power = fft_out.real * fft_out.real + fft_out.imag * fft_out.imag
        scale = 1.0 / (n_frames * 0.5)

        raw_bars: list[float] = []
        for i, (lo, hi) in enumerate(self._np_bins):
            mag = float(np.sqrt(np.mean(power[lo:hi]))) * scale
            raw_bars.append(_amp_to_norm(mag * self._tilts[i] * 2.2))
        return raw_bars

    def _compute_raw_stdlib(self, pcm_bytes: bytes) -> list[float]:
        n_frames = len(pcm_bytes) // BYTES_PER_FRAME
        if n_frames < 16:
            return [0.0] * self.num_bars
        floats = struct.unpack(f"<{n_frames * 2}f", pcm_bytes[: n_frames * BYTES_PER_FRAME])
        mono: list[float] = []
        step = max(1, n_frames // 256)
        max_abs = 0.0
        for i in range(0, n_frames * 2, 2 * step):
            m = 0.5 * (floats[i] + floats[i + 1])
            am = abs(m)
            if am > max_abs:
                max_abs = am
            mono.append(m)

        if max_abs < 1e-5:
            return [0.0] * self.num_bars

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
            raw_bars.append(_amp_to_norm(mag * self._tilts[idx] * 2.2))
        return raw_bars

    def process_pcm(self, pcm_bytes: bytes, dt: float = 0.04, force_stdlib: bool = False) -> dict[str, Any]:
        if not force_stdlib and _get_numpy() is not None:
            raw_bars = self._compute_raw_numpy(pcm_bytes)
        else:
            raw_bars = self._compute_raw_stdlib(pcm_bytes)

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

        return self._snapshot()


_PKG_LIB_RE = re.compile(r"^[A-Za-z0-9._+-]+$")
_PKG_DEFINE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:=[A-Za-z0-9_./+-]+)?$")
_SAFE_EXACT_FLAGS = frozenset({"-pthread", "-fno-strict-aliasing", "-fno-strict-overflow", "-fwrapv"})


def _filter_pkg_config_flags(flags: list[str]) -> list[str] | None:
    """Allow only safe include/library/define flags from pkg-config."""
    out: list[str] = []
    for flag in flags:
        if not flag or "\x00" in flag or flag.startswith("@"):
            return None
        if flag in _SAFE_EXACT_FLAGS:
            out.append(flag)
            continue
        if flag.startswith(("-I", "-L")):
            val = flag[2:]
            if not val:
                return None
            p = Path(val)
            if not p.is_absolute() or ".." in p.parts:
                return None
            out.append(flag)
            continue
        if flag.startswith("-l"):
            val = flag[2:]
            if not _PKG_LIB_RE.match(val):
                return None
            out.append(flag)
            continue
        if flag.startswith("-D"):
            val = flag[2:]
            if not _PKG_DEFINE_RE.match(val):
                return None
            out.append(flag)
            continue
        return None
    return out


def cached_meter_dir() -> Path:
    return xdg_base_dir("XDG_CACHE_HOME", ".cache") / APP_DIR_NAME


def find_ready_native_binary(
    source_path: Path | None = None,
    cache_dir: Path | None = None,
) -> Path | None:
    src = source_path or Path(__file__).resolve().with_name("dotui_meter.c")
    local_bin = src.with_name("dotui-meter")
    try:
        local_st = os.lstat(local_bin)
    except OSError:
        local_st = None
    if (
        local_st is not None
        and stat.S_ISREG(local_st.st_mode)
        and local_st.st_uid == os.geteuid()
        and (local_st.st_mode & 0o022) == 0
        and os.access(local_bin, os.X_OK)
    ):
        try:
            if not src.is_file() or local_st.st_mtime >= src.stat().st_mtime:
                return local_bin
        except OSError:
            return local_bin

    if not src.is_file():
        return None
    try:
        src_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    except OSError:
        return None

    cdir = cache_dir or cached_meter_dir()
    cached_bin = cdir / "dotui-meter"
    try:
        dir_fd = open_validated_app_dir(cached_bin, dir_mode=0o700, create=False)
    except OSError:
        return None
    if dir_fd is None:
        return None

    euid = os.geteuid()
    bin_fd = -1
    hash_fd = -1
    try:
        bin_fd = os.open("dotui-meter", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        bin_st = os.fstat(bin_fd)
        if (
            not stat.S_ISREG(bin_st.st_mode)
            or bin_st.st_uid != euid
            or (bin_st.st_mode & 0o022) != 0
            or (bin_st.st_mode & stat.S_IXUSR) == 0
        ):
            return None

        hash_fd = os.open("dotui-meter.sha256", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        hash_st = os.fstat(hash_fd)
        if (
            not stat.S_ISREG(hash_st.st_mode)
            or hash_st.st_uid != euid
            or (hash_st.st_mode & 0o022) != 0
        ):
            return None
        with os.fdopen(hash_fd, "r", encoding="utf-8") as fh:
            hash_fd = -1
            if fh.read().strip() == src_hash:
                return cached_bin
    except OSError:
        return None
    finally:
        if bin_fd >= 0:
            try:
                os.close(bin_fd)
            except OSError:
                pass
        if hash_fd >= 0:
            try:
                os.close(hash_fd)
            except OSError:
                pass
        os.close(dir_fd)
    return None


def ensure_native_meter_binary(
    source_path: Path | None = None,
    cache_dir: Path | None = None,
) -> Path | None:
    ready = find_ready_native_binary(source_path=source_path, cache_dir=cache_dir)
    if ready is not None:
        return ready

    src = source_path or Path(__file__).resolve().with_name("dotui_meter.c")
    if not src.is_file():
        return None

    compiler = shutil.which("gcc") or shutil.which("cc")
    pkg_config = shutil.which("pkg-config")
    if not compiler or not pkg_config:
        return None

    try:
        src_hash = hashlib.sha256(src.read_bytes()).hexdigest()
        flags_proc = subprocess.run(
            [pkg_config, "--cflags", "--libs", "libpipewire-0.3"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        if flags_proc.returncode != 0:
            return None
        pw_flags = _filter_pkg_config_flags(shlex.split(flags_proc.stdout))
        if pw_flags is None:
            return None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None

    cdir = cache_dir or cached_meter_dir()
    cached_bin = cdir / "dotui-meter"
    try:
        dir_fd = open_validated_app_dir(cached_bin, dir_mode=0o700, create=True)
    except OSError:
        return None
    if dir_fd is None:
        return None

    tmp_name = ""
    try:
        for existing_name in ("dotui-meter", "dotui-meter.sha256"):
            try:
                ex_st = os.lstat(existing_name, dir_fd=dir_fd)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(ex_st.st_mode):
                return None

        tmp_fd = -1
        for _ in range(32):
            candidate = f".dotui-meter-{secrets.token_hex(8)}.tmp"
            try:
                tmp_fd = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=dir_fd,
                )
                tmp_name = candidate
                break
            except FileExistsError:
                continue
        if tmp_fd < 0:
            return None
        os.close(tmp_fd)

        out_path = str(cdir.resolve(strict=True) / tmp_name)
        comp = subprocess.run(
            [compiler, "-O2", "-Wall", "-Wextra", str(src), *pw_flags, "-lm", "-o", out_path],
            capture_output=True,
            timeout=20.0,
            check=False,
        )
        if comp.returncode != 0:
            return None

        bin_fd = os.open(tmp_name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        try:
            bin_st = os.fstat(bin_fd)
            if not stat.S_ISREG(bin_st.st_mode) or bin_st.st_uid != os.geteuid():
                return None
            os.fchmod(bin_fd, 0o700)
        finally:
            os.close(bin_fd)

        os.replace(tmp_name, "dotui-meter", src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        tmp_name = ""

        atomic_write_bytes_in_dir_fd(
            dir_fd,
            "dotui-meter.sha256",
            (src_hash + "\n").encode("utf-8"),
            file_mode=0o600,
            tmp_prefix=".dotui-meter-hash-",
        )
        return cached_bin
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if tmp_name:
            try:
                os.unlink(tmp_name, dir_fd=dir_fd)
            except OSError:
                pass
        os.close(dir_fd)


class PipeWireAudioMeter:
    """Supervises native dotui-meter (or pw-cat fallback) ONLY when enabled."""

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
        self._proc: subprocess.Popen[Any] | None = None
        self._proc_is_native: bool = False
        self._auto_build_attempted: bool = False
        self._analyzer = AudioAnalyzer()
        self._thread: threading.Thread | None = None

    def _send_native_mode_locked(self, high_rate: bool) -> bool:
        proc = self._proc
        if proc is None or not self._proc_is_native or proc.stdin is None:
            return False
        if proc.poll() is not None:
            return False
        try:
            proc.stdin.write("h\n" if high_rate else "m\n")
            proc.stdin.flush()
            return True
        except OSError:
            return False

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
            if was_enabled and not self._enabled:
                self._terminate_proc_locked()
            elif self._enabled and was_high != self._high_rate and self._proc_is_native:
                if not self._send_native_mode_locked(self._high_rate):
                    self._terminate_proc_locked()
        self._wake.set()
        if was_enabled and not enabled:
            self._emit_meter(self._analyzer.reset())

    def _resolve_native_binary(self) -> Path | None:
        ready = find_ready_native_binary()
        if ready is not None:
            return ready
        if self._auto_build_attempted:
            return None
        self._auto_build_attempted = True
        return ensure_native_meter_binary()

    def _terminate_proc_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._proc_is_native = False
        if proc is not None:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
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
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except OSError:
            self._wake.wait(2.0)
            return

        with self._lock:
            if not self._enabled or self._stop.is_set():
                try:
                    proc.terminate()
                except OSError:
                    pass
                return
            self._proc = proc
            self._proc_is_native = True
            if self._high_rate != high_rate:
                self._send_native_mode_locked(self._high_rate)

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

            native_bin = self._resolve_native_binary()
            if native_bin is not None:
                self._run_native_once(native_bin, high_rate)
                if not self._stop.is_set():
                    with self._lock:
                        still_enabled = self._enabled
                    if still_enabled:
                        self._wake.wait(1.0)
                continue

            fmt = query_pipewire_format(self._target)
            if fmt:
                self._emit_format(fmt)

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
                self._proc_is_native = False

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

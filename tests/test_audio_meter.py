#!/usr/bin/env python3
"""Unit tests for DotUI's real-time PipeWire audio analyzer and format parser."""

from __future__ import annotations

import io
import json
import math
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import audio_meter as meter  # noqa: E402


def _make_stereo_sine(freq_hz: float, n_frames: int = 2048, amp_l: float = 0.5, amp_r: float = 0.5) -> bytes:
    buf = bytearray()
    for i in range(n_frames):
        s = math.sin(2.0 * math.pi * freq_hz * i / meter.SAMPLE_RATE)
        buf.extend(struct.pack("<ff", s * amp_l, s * amp_r))
    return bytes(buf)


class TestAudioMeter(unittest.TestCase):
    def test_format_audio_label_and_pipewire_dump_parser(self) -> None:
        self.assertEqual(meter.format_audio_label(44100, "F32LE", 2), "44.1 kHz · F32")
        self.assertEqual(meter.format_audio_label(48000, "S24LE", 2), "48 kHz · S24")
        nodes = [
            {"id": 10, "info": {"props": {"node.name": "other"}}},
            {
                "id": 126,
                "info": {
                    "props": {"node.name": "spotify", "application.name": "Spotify"},
                    "params": {
                        "Format": [
                            {"mediaType": "audio", "format": "F32LE", "rate": 44100, "channels": 2}
                        ]
                    },
                },
            },
        ]
        parsed = meter.parse_pipewire_format_dump(nodes)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["label"], "44.1 kHz · F32")
        self.assertEqual(parsed["rate"], 44100)

    def test_analyzer_silence_spectrum_and_peaks_without_vu(self) -> None:
        for force_stdlib in (False, True):
            with self.subTest(force_stdlib=force_stdlib):
                az = meter.AudioAnalyzer()
                silence = b"\x00" * (1024 * meter.BYTES_PER_FRAME)
                res = az.process_pcm(silence, force_stdlib=force_stdlib)
                self.assertEqual(set(res.keys()), {"bars", "peaks", "mini"})
                self.assertEqual(len(res["bars"]), 20)
                self.assertEqual(len(res["peaks"]), 20)
                self.assertEqual(len(res["mini"]), 4)
                self.assertEqual(max(res["bars"]), 0.0)

                # Low frequency (100 Hz) should energize low bars much more than high bars
                low_pcm = _make_stereo_sine(100.0, n_frames=2048, amp_l=0.6, amp_r=0.6)
                res_low = az.process_pcm(low_pcm, force_stdlib=force_stdlib)
                self.assertGreater(max(res_low["bars"][:5]), max(res_low["bars"][15:]))

                # Peak-hold stays above bar when signal drops to silence
                res_after = az.process_pcm(silence, dt=0.04, force_stdlib=force_stdlib)
                self.assertGreater(max(res_after["peaks"][:5]), max(res_after["bars"][:5]))

    def test_native_c_meter_stdin_test_and_silence_fast_path(self) -> None:
        native_bin = ROOT / "backend" / "dotui-meter"
        if not native_bin.is_file():
            self.skipTest("native dotui-meter binary not compiled")

        pcm = _make_stereo_sine(100.0, n_frames=4096, amp_l=0.8, amp_r=0.8)
        proc = subprocess.run(
            [str(native_bin), "--fps", "25", "--stdin-test"],
            input=pcm,
            capture_output=True,
            check=True,
        )
        lines = [json.loads(l) for l in proc.stdout.decode("utf-8").splitlines() if l.strip()]
        self.assertGreaterEqual(len(lines), 1)
        data = lines[-1]["data"]
        self.assertEqual(set(data.keys()), {"bars", "peaks", "mini"})
        self.assertEqual(len(data["bars"]), 20)
        self.assertEqual(len(data["peaks"]), 20)
        self.assertEqual(len(data["mini"]), 4)
        self.assertGreater(max(data["bars"][:5]), max(data["bars"][15:]))

        # Pure silence emits once (silence fast-path suppresses duplicate zero frames)
        silence = b"\x00" * (16384 * meter.BYTES_PER_FRAME)
        proc_silent = subprocess.run(
            [str(native_bin), "--fps", "25", "--stdin-test"],
            input=silence,
            capture_output=True,
            check=True,
        )
        silent_lines = [json.loads(l) for l in proc_silent.stdout.decode("utf-8").splitlines() if l.strip()]
        self.assertEqual(len(silent_lines), 1)
        self.assertEqual(max(silent_lines[0]["data"]["bars"]), 0.0)

        # Mini-only mode emits compact 4-bar payload only
        proc_mini = subprocess.run(
            [str(native_bin), "--fps", "12", "--mini-only", "--stdin-test"],
            input=pcm,
            capture_output=True,
            check=True,
        )
        mini_lines = [json.loads(l) for l in proc_mini.stdout.decode("utf-8").splitlines() if l.strip()]
        self.assertGreaterEqual(len(mini_lines), 1)
        self.assertEqual(list(mini_lines[-1]["data"].keys()), ["mini"])
        self.assertEqual(len(mini_lines[-1]["data"]["mini"]), 4)

    def test_live_mode_switch_writes_stdin_without_restarting_native_proc(self) -> None:
        class _FakeProc:
            def __init__(self) -> None:
                self.stdin = io.StringIO()
                self.terminated = False

            def poll(self) -> None:
                return None

            def terminate(self) -> None:
                self.terminated = True

            def wait(self, timeout: float = 0.5) -> int:
                return 0

        pm = meter.PipeWireAudioMeter(emit_meter=lambda _d: None, emit_format=lambda _f: None)
        fake = _FakeProc()
        pm._enabled = True
        pm._high_rate = False
        pm._proc = fake  # type: ignore[assignment]
        pm._proc_is_native = True

        # Switch to high_rate -> writes "h\n" without terminating process
        pm.configure(enabled=True, high_rate=True)
        self.assertFalse(fake.terminated)
        self.assertEqual(fake.stdin.getvalue(), "h\n")

        # Switch back to mini -> writes "m\n" without terminating process
        pm.configure(enabled=True, high_rate=False)
        self.assertFalse(fake.terminated)
        self.assertEqual(fake.stdin.getvalue(), "h\nm\n")

        # Cleanup without spawning loop
        pm._enabled = False
        pm._proc = None


if __name__ == "__main__":
    unittest.main()

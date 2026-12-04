#!/usr/bin/env python3
"""Unit tests for DotUI's Soloist WebSocket bridge and safety helpers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import dotui_bridge as bridge  # noqa: E402


class MockSoloistWSServer:
    """Minimal RFC 6455 loopback server for testing LoopbackWebSocketClient."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(1)
        self.received: list[dict] = []
        self.pong_received = threading.Event()
        self.expected_count = 2
        self.all_received = threading.Event()
        self._client: socket.socket | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _send_server_frame(self, conn: socket.socket, opcode: int, payload: bytes) -> None:
        hdr = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            hdr.append(length)
        elif length < 65536:
            hdr.append(126)
            hdr.extend(struct.pack("!H", length))
        else:
            hdr.append(127)
            hdr.extend(struct.pack("!Q", length))
        conn.sendall(bytes(hdr) + payload)

    def _recv_exact(self, conn: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise EOFError
            buf.extend(chunk)
        return bytes(buf)

    def _serve(self) -> None:
        try:
            conn, _ = self._sock.accept()
            self._client = conn
            req = b""
            while b"\r\n\r\n" not in req:
                req += conn.recv(4096)
            headers = {}
            for line in req.decode("iso-8859-1").split("\r\n")[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            accept = base64.b64encode(
                hashlib.sha1((headers["sec-websocket-key"] + bridge.WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            conn.sendall(
                (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                ).encode("ascii")
            )

            # Push initial Soloist handshake events + a ping frame
            self._send_server_frame(
                conn,
                0x1,
                json.dumps({
                    "type": "auth_state",
                    "logged_in": True,
                    "is_active": True,
                    "device_name": "Omarchy Speaker",
                }).encode("utf-8"),
            )
            self._send_server_frame(conn, 0x9, b"hb")
            self._send_server_frame(
                conn,
                0x1,
                json.dumps({
                    "type": "playback_state",
                    "status": "playing",
                    "item": {
                        "uri": "spotify:track:2JRo0gjbX4GrCqBYdRohoo",
                        "entity_type": "track",
                        "decorations": {
                            "identity": {"name": "Test Track"},
                            "creators": [{"entity": {"decorations": {"identity": {"name": "Test Artist"}}}}],
                            "parent": {"entity": {"decorations": {"identity": {"name": "Test Album"}}}},
                            "visual_identity": {"cover": [{"url": "https://i.scdn.co/image/abc", "size": "large"}]},
                            "playback": {"duration_ms": 185000},
                        },
                    },
                    "position": {"position_ms": 12000, "timestamp_ms": 1717000000000, "speed": 1.0},
                    "volume": 65,
                    "is_active": True,
                    "options": {"shuffle": True, "repeat": "context"},
                }).encode("utf-8"),
            )

            while not self._stop.is_set():
                hdr = self._recv_exact(conn, 2)
                opcode = hdr[0] & 0x0F
                masked = bool(hdr[1] & 0x80)
                length = hdr[1] & 0x7F
                if length == 126:
                    length = struct.unpack("!H", self._recv_exact(conn, 2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", self._recv_exact(conn, 8))[0]
                assert masked, "RFC 6455 requires client frames to be masked"
                mask = self._recv_exact(conn, 4)
                payload = self._recv_exact(conn, length) if length else b""
                unmasked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
                if opcode == 0xA:
                    self.pong_received.set()
                elif opcode == 0x1:
                    self.received.append(json.loads(unmasked.decode("utf-8")))
                    if len(self.received) >= self.expected_count:
                        self.all_received.set()
                elif opcode == 0x8:
                    break
        except (OSError, EOFError):
            pass

    def close(self) -> None:
        self._stop.set()
        if self._client:
            try:
                self._client.close()
            except OSError:
                pass
        try:
            self._sock.close()
        except OSError:
            pass


class TestDotuiBridge(unittest.TestCase):
    def test_discover_endpoint_from_runtime_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            self.assertIsNone(bridge.discover_ws_endpoint(data_dir=tmp))
            (p / "ws.addr").write_text("127.0.0.1\n", encoding="utf-8")
            (p / "ws.port").write_text("9123\n", encoding="utf-8")
            self.assertEqual(bridge.discover_ws_endpoint(data_dir=tmp), ("127.0.0.1", 9123, tmp))

    def test_discover_rejects_non_loopback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "ws.addr").write_text("0.0.0.0\n", encoding="utf-8")
            (p / "ws.port").write_text("9123\n", encoding="utf-8")
            self.assertIsNone(bridge.discover_ws_endpoint(data_dir=tmp))
        self.assertIsNone(bridge.discover_ws_endpoint(ws_endpoint="ws://192.168.1.5:9090"))
        self.assertEqual(
            bridge.discover_ws_endpoint(ws_endpoint="127.0.0.1:9090"),
            ("127.0.0.1", 9090, "override"),
        )

    def test_normalize_entity_decorations_and_safety(self) -> None:
        raw = {
            "uri": "spotify:track:12345",
            "entity_type": "track",
            "decorations": {
                "identity": {"name": '<img src="https://evil.invalid/x"> ' + ("A" * 400)},
                "creators": [
                    {"entity": {"decorations": {"identity": {"name": "Artist 1"}}}},
                    {"entity": {"decorations": {"identity": {"name": "Artist 2"}}}},
                ],
                "parent": {"entity": {"decorations": {"identity": {"name": "Album X"}}}},
                "visual_identity": {
                    "cover": [
                        {"url": "http://insecure.invalid/a.jpg", "size": "large"},
                        {"url": "https://i.scdn.co/image/ok", "size": "medium"},
                    ]
                },
                "playback": {"duration_ms": 210000},
            },
        }
        norm = bridge.normalize_entity(raw)
        self.assertLessEqual(len(norm["title"]), bridge.MAX_TEXT_LEN)
        self.assertEqual(norm["artist"], "Artist 1, Artist 2")
        self.assertEqual(norm["primaryArtist"], "Artist 1")
        self.assertEqual(norm["album"], "Album X")
        self.assertEqual(norm["artUrl"], "https://i.scdn.co/image/ok")
        self.assertEqual(norm["durationMs"], 210000)

    def test_repeat_command_ordering(self) -> None:
        self.assertEqual(
            bridge.repeat_commands_for_mode("off"),
            [
                {"type": "command", "command": "set_repeat_track", "enabled": False},
                {"type": "command", "command": "set_repeat_context", "enabled": False},
            ],
        )
        self.assertEqual(
            bridge.repeat_commands_for_mode("context"),
            [
                {"type": "command", "command": "set_repeat_track", "enabled": False},
                {"type": "command", "command": "set_repeat_context", "enabled": True},
            ],
        )
        self.assertEqual(
            bridge.repeat_commands_for_mode("track"),
            [
                {"type": "command", "command": "set_repeat_context", "enabled": False},
                {"type": "command", "command": "set_repeat_track", "enabled": True},
            ],
        )

    def test_websocket_client_handshake_events_ping_and_commands(self) -> None:
        server = MockSoloistWSServer()
        server.start()
        client = bridge.LoopbackWebSocketClient("127.0.0.1", server.port, timeout=3.0)
        try:
            client.connect()
            state = bridge.SoloistState()

            msg1 = json.loads(client.recv_text() or "{}")
            self.assertTrue(state.apply_event(msg1))
            msg2 = json.loads(client.recv_text() or "{}")
            self.assertTrue(state.apply_event(msg2))

            self.assertTrue(server.pong_received.wait(timeout=2.0))
            snap = state.snapshot()
            self.assertTrue(snap["loggedIn"])
            self.assertTrue(snap["isPlaying"])
            self.assertEqual(snap["deviceName"], "Omarchy Speaker")
            self.assertEqual(snap["trackTitle"], "Test Track")
            self.assertEqual(snap["trackArtist"], "Test Artist")
            self.assertEqual(snap["trackAlbum"], "Test Album")
            self.assertEqual(snap["volume"], 65)
            self.assertTrue(snap["shuffle"])
            self.assertEqual(snap["repeatMode"], "context")

            client.send_json({"type": "command", "command": "pause"})
            client.send_json({"type": "command", "command": "set_volume", "volume": 50})
            self.assertTrue(server.all_received.wait(timeout=2.0))
            client.close()
        finally:
            server.close()

        self.assertEqual(
            server.received,
            [
                {"type": "command", "command": "pause"},
                {"type": "command", "command": "set_volume", "volume": 50},
            ],
        )

    def test_uri_validation(self) -> None:
        self.assertTrue(bridge.is_valid_spotify_uri("spotify:track:6rqhFgbbKwnb9MLmUQDhG6"))
        self.assertTrue(bridge.is_valid_spotify_uri("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"))
        self.assertTrue(bridge.is_valid_spotify_uri("spotify:user:nordbergmikael:collection"))
        self.assertFalse(bridge.is_valid_spotify_uri("spotify:user:bad/id:collection"))
        self.assertFalse(bridge.is_valid_spotify_uri("spotify:track:bad;rm -rf /"))
        self.assertFalse(bridge.is_valid_spotify_uri("https://open.spotify.com/track/123"))

    def test_play_pause_and_resume_use_soloist_play_command(self) -> None:
        sent: list[dict] = []
        b = bridge.DotuiBridge(emit=lambda _ev: None)
        b._send_soloist = lambda cmd: (sent.append(cmd) or True)  # type: ignore[method-assign]

        b._state.status = "paused"
        b.handle_action({"action": "play_pause"})
        b.handle_action({"action": "resume"})
        b._state.status = "playing"
        b.handle_action({"action": "play_pause"})
        b.handle_action({"action": "get_queue"})

        self.assertEqual(
            sent,
            [
                {"type": "command", "command": "play"},
                {"type": "command", "command": "play"},
                {"type": "command", "command": "pause"},
                {"type": "command", "command": "get_queue", "limit": 20},
            ],
        )

    def test_queue_changed_parses_upcoming_key(self) -> None:
        state = bridge.SoloistState()
        changed = state.apply_event({
            "type": "queue_changed",
            "previous": [{"source": "context", "item": {"uri": "spotify:track:prev1", "decorations": {"identity": {"name": "Prev"}}}}],
            "upcoming": [
                {
                    "source": "context",
                    "item": {
                        "uri": "spotify:track:next1",
                        "entity_type": "track",
                        "decorations": {
                            "identity": {"name": "Up Next 1"},
                            "creators": [{"entity": {"decorations": {"identity": {"name": "Artist A"}}}}],
                            "playback": {"duration_ms": 200000},
                        },
                    },
                }
            ],
        })
        self.assertTrue(changed)
        snap = state.snapshot()
        self.assertEqual(len(snap["queueItems"]), 1)
        self.assertEqual(snap["queueItems"][0]["title"], "Up Next 1")
        self.assertEqual(snap["queueItems"][0]["artist"], "Artist A")
        self.assertEqual(snap["queueItems"][0]["uri"], "spotify:track:next1")

    def test_options_changed_updates_shuffle_and_repeat(self) -> None:
        state = bridge.SoloistState()
        self.assertTrue(
            state.apply_event({"type": "options_changed", "options": {"shuffle": True, "repeat": "track"}})
        )
        snap = state.snapshot()
        self.assertTrue(snap["shuffle"])
        self.assertEqual(snap["repeatMode"], "track")

        self.assertTrue(
            state.apply_event({"type": "options_changed", "options": {"shuffle": False, "repeat": "off"}})
        )
        snap2 = state.snapshot()
        self.assertFalse(snap2["shuffle"])
        self.assertEqual(snap2["repeatMode"], "off")

    def test_parse_soloist_version_and_expiry_thresholds(self) -> None:
        line = "soloist 1.4.0.29 build 1796104864 (20261201) (gcedbef4d51) (linux/x86_64)"
        # 1 day after build -> 89 days left, not expiring soon
        info_ok = bridge.parse_soloist_version(line, now_ts=1796104864 + 86400)
        self.assertIsNotNone(info_ok)
        assert info_ok is not None
        self.assertEqual(info_ok["version"], "1.4.0.29")
        self.assertEqual(info_ok["daysRemaining"], 89)
        self.assertFalse(info_ok["expiringSoon"])
        self.assertFalse(info_ok["expired"])

        # 80 days after build -> 10 days left, expiringSoon=True
        info_soon = bridge.parse_soloist_version(line, now_ts=1796104864 + 80 * 86400)
        assert info_soon is not None
        self.assertEqual(info_soon["daysRemaining"], 10)
        self.assertTrue(info_soon["expiringSoon"])
        self.assertFalse(info_soon["expired"])

        # 91 days after build -> expired=True
        info_exp = bridge.parse_soloist_version(line, now_ts=1796104864 + 91 * 86400)
        assert info_exp is not None
        self.assertEqual(info_exp["daysRemaining"], 0)
        self.assertFalse(info_exp["expiringSoon"])
        self.assertTrue(info_exp["expired"])

        # Fallback to (YYYYMMDD) when build timestamp is absent
        info_fb = bridge.parse_soloist_version("soloist 1.5.0 (20261201)", now_ts=1796104864 + 86400)
        assert info_fb is not None
        self.assertEqual(info_fb["version"], "1.5.0")
        self.assertEqual(info_fb["buildDate"], "2026-12-01")

    def test_hyprland_monitors_locked_detection(self) -> None:
        self.assertFalse(bridge.is_hyprland_monitors_locked(None))
        self.assertFalse(bridge.is_hyprland_monitors_locked([]))
        self.assertFalse(bridge.is_hyprland_monitors_locked([{"name": "DP-1", "solitaryBlockedBy": ["WINDOWED"]}]))
        self.assertTrue(bridge.is_hyprland_monitors_locked([
            {"name": "DP-1", "solitaryBlockedBy": ["WINDOWED"]},
            {"name": "DP-2", "solitaryBlockedBy": ["LOCK"]},
        ]))

    def test_discover_endpoint_falls_back_to_xdg_state_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_home = Path(tmp) / "data"
            state_home = Path(tmp) / "state"
            state_soloist = state_home / "soloist"
            state_soloist.mkdir(parents=True)
            (state_soloist / "ws.addr").write_text("127.0.0.1\n", encoding="utf-8")
            (state_soloist / "ws.port").write_text("9456\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home), "XDG_STATE_HOME": str(state_home)}):
                self.assertEqual(
                    bridge.discover_ws_endpoint(),
                    ("127.0.0.1", 9456, str(state_soloist)),
                )

                # Prefer XDG_DATA_HOME/soloist when both exist
                data_soloist = data_home / "soloist"
                data_soloist.mkdir(parents=True)
                (data_soloist / "ws.addr").write_text("127.0.0.1\n", encoding="utf-8")
                (data_soloist / "ws.port").write_text("9111\n", encoding="utf-8")
                self.assertEqual(
                    bridge.discover_ws_endpoint(),
                    ("127.0.0.1", 9111, str(data_soloist)),
                )

    def test_web_login_with_invalid_client_id_preserves_validation_error(self) -> None:
        events: list[dict] = []
        b = bridge.DotuiBridge(emit=events.append)
        with mock.patch.object(b._auth, "start_login") as start_mock:
            b.handle_action({"action": "web_login", "clientId": "bad id!"})
            start_mock.assert_not_called()
        auth_events = [e for e in events if e.get("event") == "web_auth"]
        self.assertTrue(auth_events)
        self.assertIn("Invalid Spotify Client ID", auth_events[-1]["data"]["error"])

    def test_copy_to_clipboard_validation_and_invocation(self) -> None:
        self.assertFalse(bridge.copy_to_clipboard(""))
        self.assertFalse(bridge.copy_to_clipboard("x" * 2049))
        with mock.patch("dotui_bridge.shutil.which", return_value="/usr/bin/wl-copy"):
            with mock.patch("dotui_bridge.subprocess.Popen") as popen_mock:
                self.assertTrue(bridge.copy_to_clipboard("http://127.0.0.1:8888/callback"))
                popen_mock.assert_called_once()
                args = popen_mock.call_args.args[0]
                self.assertEqual(args, ["/usr/bin/wl-copy", "--", "http://127.0.0.1:8888/callback"])

    def test_relative_xdg_dirs_and_hyprland_sig_traversal_rejected(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": "rel/data", "XDG_STATE_HOME": "rel/state"}):
            self.assertEqual(bridge.default_soloist_data_dir(), Path.home() / ".local" / "share" / "soloist")
            self.assertEqual(bridge.default_soloist_state_dir(), Path.home() / ".local" / "state" / "soloist")

        with mock.patch.dict(
            os.environ,
            {"XDG_RUNTIME_DIR": "/run/user/1000", "HYPRLAND_INSTANCE_SIGNATURE": "../../etc"},
        ):
            self.assertFalse(bridge.is_hyprland_session_locked())

        with mock.patch.dict(
            os.environ,
            {"XDG_RUNTIME_DIR": "relative/runtime", "HYPRLAND_INSTANCE_SIGNATURE": "abc123"},
        ):
            self.assertFalse(bridge.is_hyprland_session_locked())

    def test_discover_ws_rejects_symlinks_and_oversized_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "soloist"
            base.mkdir()
            outside = Path(tmp) / "outside"
            outside.write_text("127.0.0.1\n", encoding="utf-8")
            (base / "ws.addr").symlink_to(outside)
            (base / "ws.port").write_text("9090\n", encoding="utf-8")
            self.assertIsNone(bridge.discover_ws_endpoint(data_dir=str(base)))

            (base / "ws.addr").unlink()
            (base / "ws.addr").write_text("1" * 512, encoding="utf-8")
            self.assertIsNone(bridge.discover_ws_endpoint(data_dir=str(base)))

    def test_sanitize_https_url_web_configure_and_oversized_ws_ping(self) -> None:
        self.assertEqual(bridge.sanitize_https_url("https://i.scdn.co/image/ok"), "https://i.scdn.co/image/ok")
        self.assertEqual(bridge.sanitize_https_url("https://127.0.0.1/x"), "")
        self.assertEqual(bridge.sanitize_https_url("https://localhost/x"), "")
        self.assertEqual(bridge.sanitize_https_url("https://user:pass@i.scdn.co/x"), "")

        b = bridge.DotuiBridge(emit=lambda _ev: None)
        b.handle_action({"action": "web_configure", "clientId": "", "redirectPort": "not-a-number"})
        b._web_pool.shutdown(wait=False)

        ws = bridge.LoopbackWebSocketClient("127.0.0.1", 12345)
        ws._sock = object()  # type: ignore[assignment]
        # Ping frame (0x89) with 126-byte length indicator (126 -> 126 bytes) exceeds RFC 6455 125-byte cap
        ws._recv_buf = bytearray([0x89, 126, 0x00, 126]) + bytearray(b"x" * 126)
        with self.assertRaises(bridge.WebSocketError):
            ws.recv_text()


if __name__ == "__main__":
    unittest.main()

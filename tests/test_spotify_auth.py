#!/usr/bin/env python3
"""Unit tests for Spotify OAuth 2.0 PKCE auth manager."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import spotify_auth as auth  # noqa: E402


class TestSpotifyAuth(unittest.TestCase):
    def test_pkce_s256_rfc7636_vector(self) -> None:
        # RFC 7636 Appendix B test vector
        verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        expected = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        self.assertEqual(auth.code_challenge_s256(verifier), expected)

    def test_client_id_config_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            tok = Path(tmp) / "tokens.json"
            mgr = auth.SpotifyAuthManager(config_path=cfg, tokens_path=tok, opener=lambda _u: None)

            self.assertFalse(mgr.save_client_id("too-short!"))
            self.assertTrue(mgr.save_client_id("a1b2c3d4e5f6g7h8i9j0"))
            self.assertEqual(mgr.effective_client_id(), "a1b2c3d4e5f6g7h8i9j0")

            # shell.json override wins over saved config
            mgr.configure(client_id_override="z9y8x7w6v5u4t3s2r1q0", redirect_port=9191)
            self.assertEqual(mgr.effective_client_id(), "z9y8x7w6v5u4t3s2r1q0")
            self.assertEqual(mgr.redirect_uri(), "http://127.0.0.1:9191/callback")

    def test_loopback_pkce_login_refresh_and_logout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            tok = Path(tmp) / "tokens.json"
            opened_urls: list[str] = []
            token_calls: list[dict[str, str]] = []

            def fake_token_http(url: str, form: dict[str, str]) -> tuple[int, dict]:
                token_calls.append(form)
                if form["grant_type"] == "authorization_code":
                    return 200, {
                        "access_token": "acc_1",
                        "refresh_token": "ref_1",
                        "expires_in": 3600,
                        "scope": auth.SCOPES,
                    }
                return 200, {
                    "access_token": "acc_2",
                    "refresh_token": "ref_2",
                    "expires_in": 3600,
                }

            mgr = auth.SpotifyAuthManager(
                config_path=cfg,
                tokens_path=tok,
                opener=lambda u: opened_urls.append(u),
                token_http_fn=fake_token_http,
            )
            mgr.save_client_id("a1b2c3d4e5f6g7h8i9j0")

            auth_url = mgr.start_login(bind_port=0)
            self.assertEqual(len(opened_urls), 1)
            parsed = urlparse(auth_url)
            qs = parse_qs(parsed.query)
            state = qs["state"][0]
            redirect_uri = qs["redirect_uri"][0]
            self.assertTrue(redirect_uri.startswith("http://127.0.0.1:"))

            # Wrong state must be rejected with HTTP 400
            with self.assertRaises(HTTPError) as ctx:
                urlopen(f"{redirect_uri}?state=WRONG&code=abc", timeout=3)
            self.assertEqual(ctx.exception.code, 400)

            # Valid state exchanges code and writes 0600 tokens.json
            with urlopen(f"{redirect_uri}?state={state}&code=good_code", timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

            self.assertTrue(tok.is_file())
            mode = stat.S_IMODE(os.stat(tok).st_mode)
            self.assertEqual(mode, 0o600)

            st = mgr.status()
            self.assertTrue(st["authenticated"])
            self.assertNotIn("access_token", st)
            self.assertNotIn("refresh_token", st)
            self.assertEqual(mgr.get_access_token(), "acc_1")

            # Force refresh rotates token
            self.assertEqual(mgr.get_access_token(force_refresh=True), "acc_2")
            self.assertEqual(len(token_calls), 2)

            # Logout removes tokens.json
            mgr.logout()
            self.assertFalse(tok.exists())
            self.assertFalse(mgr.status()["authenticated"])

    def test_concurrent_refresh_only_calls_token_endpoint_once(self) -> None:
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            tok = Path(tmp) / "tokens.json"
            refresh_calls = 0
            call_lock = threading.Lock()

            def fake_token_http(url: str, form: dict[str, str]) -> tuple[int, dict]:
                nonlocal refresh_calls
                time.sleep(0.05)
                with call_lock:
                    refresh_calls += 1
                    n = refresh_calls
                if n > 1:
                    # Simulate rotating refresh token rejection on duplicate call
                    return 400, {"error": "invalid_grant"}
                return 200, {
                    "access_token": "acc_refreshed",
                    "refresh_token": "ref_rotated",
                    "expires_in": 3600,
                }

            mgr = auth.SpotifyAuthManager(
                config_path=cfg,
                tokens_path=tok,
                opener=lambda _u: None,
                token_http_fn=fake_token_http,
            )
            mgr.save_client_id("a1b2c3d4e5f6g7h8i9j0")
            mgr._tokens = {
                "access_token": "acc_expired",
                "refresh_token": "ref_old",
                "expires_at": int(time.time()) - 10,
                "client_id": "a1b2c3d4e5f6g7h8i9j0",
            }

            results: list[str] = []
            errors: list[Exception] = []

            def worker() -> None:
                try:
                    results.append(mgr.get_access_token())
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            t1 = threading.Thread(target=worker)
            t2 = threading.Thread(target=worker)
            t1.start()
            t2.start()
            t1.join(timeout=3.0)
            t2.join(timeout=3.0)

            self.assertEqual(errors, [])
            self.assertEqual(results, ["acc_refreshed", "acc_refreshed"])
            self.assertEqual(refresh_calls, 1)
            self.assertTrue(mgr.status()["authenticated"])

    def test_rejects_symlinked_config_and_state_dirs_and_relative_xdg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared_cfg = Path(tmp) / "shared_cfg"
            shared_cfg.mkdir(mode=0o755)
            os.chmod(shared_cfg, 0o755)
            xdg_cfg = Path(tmp) / "xdg_cfg"
            xdg_cfg.mkdir(mode=0o755)
            (xdg_cfg / "dotui").symlink_to(shared_cfg)

            shared_state = Path(tmp) / "shared_state"
            shared_state.mkdir(mode=0o755)
            os.chmod(shared_state, 0o755)
            xdg_state = Path(tmp) / "xdg_state"
            xdg_state.mkdir(mode=0o755)
            (xdg_state / "dotui").symlink_to(shared_state)

            with mock.patch.dict(
                os.environ,
                {"XDG_CONFIG_HOME": str(xdg_cfg), "XDG_STATE_HOME": str(xdg_state)},
            ):
                mgr = auth.SpotifyAuthManager(
                    opener=lambda _u: None,
                    token_http_fn=lambda _u, _f: (200, {"access_token": "tok_new", "refresh_token": "ref_new"}),
                )
                self.assertFalse(mgr.save_client_id("a1b2c3d4e5f6g7h8i9j0"))
                self.assertEqual(mgr.effective_client_id(), "")
                self.assertEqual(stat.S_IMODE(os.stat(shared_cfg).st_mode), 0o755)
                self.assertFalse((shared_cfg / "config.json").exists())

                mgr._tokens = {
                    "access_token": "old",
                    "refresh_token": "ref",
                    "expires_at": int(time.time()) - 10,
                    "client_id": "a1b2c3d4e5f6g7h8i9j0",
                }
                with self.assertRaises(auth.SpotifyAuthError):
                    mgr.get_access_token()
                self.assertEqual(stat.S_IMODE(os.stat(shared_state).st_mode), 0o755)
                self.assertFalse((shared_state / "tokens.json").exists())

        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "rel/cfg", "XDG_STATE_HOME": "rel/state"}):
            self.assertEqual(auth.config_file_path(), Path.home() / ".config" / "dotui" / "config.json")
            self.assertEqual(auth.tokens_file_path(), Path.home() / ".local" / "state" / "dotui" / "tokens.json")

    def test_token_http_rejects_redirects_and_bad_loaded_tokens(self) -> None:
        class _RedirectResp:
            status = 302

            def read(self, _n: int = -1) -> bytes:
                return b""

        class _FakeConn:
            def __init__(self, *_a, **_kw) -> None:
                pass

            def request(self, *_a, **_kw) -> None:
                pass

            def getresponse(self) -> _RedirectResp:
                return _RedirectResp()

            def close(self) -> None:
                pass

        with mock.patch("spotify_auth.http.client.HTTPSConnection", _FakeConn):
            with self.assertRaises(auth.SpotifyAuthError) as ctx:
                auth._default_token_http(auth.SPOTIFY_TOKEN_URL, {"grant_type": "refresh_token"})
            self.assertIn("redirect", str(ctx.exception).lower())

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            tok = Path(tmp) / "tokens.json"
            tok.write_text('{"access_token": "bad\\r\\nInjected: 1"}', encoding="utf-8")
            os.chmod(tok, 0o600)
            mgr = auth.SpotifyAuthManager(config_path=cfg, tokens_path=tok, opener=lambda _u: None)
            self.assertFalse(mgr.status()["authenticated"])


if __name__ == "__main__":
    unittest.main()

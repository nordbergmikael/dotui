#!/usr/bin/env python3
"""Spotify OAuth 2.0 Authorization Code with PKCE over loopback 127.0.0.1.

Zero external dependencies (Python 3 stdlib only).
Tokens are persisted strictly in ~/.local/state/dotui/tokens.json (0600),
never in shell.json and never emitted to QML.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlparse

from safe_fs import (
    APP_DIR_NAME,
    atomic_write_json,
    read_json_nofollow,
    safe_unlink,
    xdg_base_dir,
)

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = (
    "playlist-read-private "
    "playlist-read-collaborative "
    "user-library-read "
    "user-library-modify "
    "user-follow-read "
    "user-read-recently-played"
)
MAX_HTTP_BYTES = 1 * 1024 * 1024
HTTP_TIMEOUT_SEC = 15.0
LOGIN_TIMEOUT_SEC = 180.0
CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9]{16,64}$")


class SpotifyAuthError(Exception):
    pass


def config_file_path() -> Path:
    return xdg_base_dir("XDG_CONFIG_HOME", ".config") / APP_DIR_NAME / "config.json"


def tokens_file_path() -> Path:
    return xdg_base_dir("XDG_STATE_HOME", ".local/state") / APP_DIR_NAME / "tokens.json"


def generate_code_verifier(length: int = 64) -> str:
    # RFC 7636 allows 43..128 unreserved chars [A-Za-z0-9-._~]
    raw = secrets.token_urlsafe(length)
    return raw[: max(43, min(128, length))]


def code_challenge_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _atomic_write_json(path: Path, data: dict[str, Any], file_mode: int, dir_mode: int = 0o700) -> None:
    atomic_write_json(path, data, file_mode=file_mode, dir_mode=dir_mode, tmp_prefix=".dotui-", sort_keys=True)


def _default_token_http(url: str, form_data: dict[str, str]) -> tuple[int, dict[str, Any]]:
    if url != SPOTIFY_TOKEN_URL:
        raise SpotifyAuthError("Refusing unexpected token URL")
    encoded = urlencode(form_data).encode("utf-8")
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "User-Agent": "DotUI/0.1",
        "Content-Length": str(len(encoded)),
    }
    conn = http.client.HTTPSConnection(
        "accounts.spotify.com",
        443,
        timeout=HTTP_TIMEOUT_SEC,
        context=ssl.create_default_context(),
    )
    try:
        conn.request("POST", "/api/token", body=encoded, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        if 300 <= status < 400:
            raise SpotifyAuthError(f"Refusing redirect on token endpoint (HTTP {status})")
        raw = resp.read(MAX_HTTP_BYTES + 1)
        if len(raw) > MAX_HTTP_BYTES:
            raise SpotifyAuthError("Token response exceeded size limit")
        try:
            body = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            if status == 200:
                raise SpotifyAuthError("Invalid JSON from token endpoint") from exc
            body = {"error": f"http_{status}"}
        if not isinstance(body, dict):
            body = {"error": f"http_{status}"}
        return status, body
    except (http.client.HTTPException, OSError) as exc:
        raise SpotifyAuthError(f"Network error: {exc}") from exc
    finally:
        try:
            conn.close()
        except OSError:
            pass


def _default_opener(url: str) -> None:
    subprocess.Popen(
        ["xdg-open", url],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class SpotifyAuthManager:
    """Manages Spotify PKCE OAuth login, token persistence, and transparent refresh."""

    def __init__(
        self,
        config_path: Path | None = None,
        tokens_path: Path | None = None,
        on_status_change: Callable[[dict[str, Any]], None] | None = None,
        opener: Callable[[str], None] | None = None,
        token_http_fn: Callable[[str, dict[str, str]], tuple[int, dict[str, Any]]] | None = None,
    ) -> None:
        self._config_path = config_path or config_file_path()
        self._tokens_path = tokens_path or tokens_file_path()
        self._on_status_change = on_status_change
        self._opener = opener or _default_opener
        self._token_http = token_http_fn or _default_token_http

        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._saved_client_id: str = ""
        self._override_client_id: str = ""
        self._redirect_port: int = 8888
        self._tokens: dict[str, Any] = {}
        self._authorizing: bool = False
        self._error: str = ""

        self._server: ThreadingHTTPServer | None = None
        self._server_timer: threading.Timer | None = None
        self._pending_state: str = ""
        self._pending_verifier: str = ""
        self._pending_redirect_uri: str = ""

        self._load_config()
        self._load_tokens()

    def _emit_status(self) -> None:
        if self._on_status_change:
            self._on_status_change(self.status())

    def _load_config(self) -> None:
        data = read_json_nofollow(self._config_path)
        if not isinstance(data, dict):
            return
        cid = str(data.get("clientId", "") or "").strip()
        if cid and CLIENT_ID_RE.match(cid):
            self._saved_client_id = cid
        port = data.get("redirectPort")
        if isinstance(port, int) and 1024 <= port <= 65535:
            self._redirect_port = port

    def _load_tokens(self) -> None:
        data = read_json_nofollow(self._tokens_path)
        if not isinstance(data, dict):
            return
        token = data.get("access_token")
        if isinstance(token, str) and token and not re.search(r"[\s\x00-\x1f\x7f]", token):
            self._tokens = data

    def effective_client_id(self) -> str:
        with self._lock:
            return self._override_client_id or self._saved_client_id

    def redirect_uri(self) -> str:
        with self._lock:
            return f"http://127.0.0.1:{self._redirect_port}/callback"

    def configure(self, client_id_override: str = "", redirect_port: int = 8888) -> None:
        with self._lock:
            cid = str(client_id_override or "").strip()
            self._override_client_id = cid if (cid and CLIENT_ID_RE.match(cid)) else ""
            try:
                port = int(redirect_port)
            except (TypeError, ValueError):
                port = 8888
            if 1024 <= port <= 65535:
                self._redirect_port = port
        self._emit_status()

    def save_client_id(self, client_id: str) -> bool:
        cid = str(client_id or "").strip()
        with self._lock:
            if cid and not CLIENT_ID_RE.match(cid):
                self._error = "Invalid Spotify Client ID format"
                self._emit_status()
                return False
            try:
                _atomic_write_json(
                    self._config_path,
                    {"clientId": cid, "redirectPort": self._redirect_port},
                    file_mode=0o600,
                    dir_mode=0o700,
                )
            except OSError as exc:
                self._error = f"Failed to save config: {exc}"
                self._emit_status()
                return False
            self._saved_client_id = cid
            self._error = ""
        self._emit_status()
        return True

    def status(self) -> dict[str, Any]:
        with self._lock:
            cid = self._override_client_id or self._saved_client_id
            authenticated = bool(self._tokens.get("access_token") or self._tokens.get("refresh_token"))
            has_lib_modify = "user-library-modify" in str(self._tokens.get("scope") or "").split()
            return {
                "hasClientId": bool(cid),
                "clientId": cid,
                "redirectPort": self._redirect_port,
                "redirectUri": f"http://127.0.0.1:{self._redirect_port}/callback",
                "hasLibraryModify": has_lib_modify,
                "authenticated": authenticated,
                "authorizing": self._authorizing,
                "error": self._error,
            }

    def _shutdown_server(self) -> None:
        with self._lock:
            srv = self._server
            self._server = None
            timer = self._server_timer
            self._server_timer = None
            self._authorizing = False
        if timer is not None:
            timer.cancel()
        if srv is not None:
            threading.Thread(target=self._close_http_server, args=(srv,), daemon=True).start()

    @staticmethod
    def _close_http_server(srv: ThreadingHTTPServer) -> None:
        try:
            srv.shutdown()
        except OSError:
            pass
        try:
            srv.server_close()
        except OSError:
            pass

    def cancel_login(self) -> None:
        self._shutdown_server()
        with self._lock:
            self._error = ""
        self._emit_status()

    def start_login(self, bind_port: int | None = None) -> str:
        """Start loopback callback server and open Spotify PKCE authorize URL."""
        cid = self.effective_client_id()
        if not cid:
            with self._lock:
                self._error = "Set your Spotify Client ID first"
            self._emit_status()
            raise SpotifyAuthError("Missing Spotify Client ID")

        self._shutdown_server()

        port = self._redirect_port if bind_port is None else bind_port
        verifier = generate_code_verifier()
        challenge = code_challenge_s256(verifier)
        state = secrets.token_urlsafe(24)

        manager = self

        class CallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return

                qs = parse_qs(parsed.query)
                got_state = (qs.get("state") or [""])[0]
                got_code = (qs.get("code") or [""])[0]
                got_error = (qs.get("error") or [""])[0]

                with manager._lock:
                    pending_state = manager._pending_state
                    if not got_state or not pending_state or not secrets.compare_digest(got_state, pending_state):
                        state_ok = False
                    else:
                        manager._pending_state = ""
                        state_ok = True
                if not state_ok:
                    self._reply_html(400, "DotUI", "Invalid OAuth state. Please try signing in again.")
                    return

                if got_error:
                    clean_err = re.sub(r"[\x00-\x1f\x7f]", " ", str(got_error)).strip()[:200]
                    with manager._lock:
                        manager._error = f"Spotify denied authorization: {clean_err}"
                    self._reply_html(400, "DotUI", "Authorization was cancelled. You can close this tab.")
                    manager._shutdown_server()
                    manager._emit_status()
                    return

                if not got_code:
                    self._reply_html(400, "DotUI", "Missing authorization code.")
                    return

                try:
                    manager._exchange_code(got_code)
                except SpotifyAuthError as exc:
                    with manager._lock:
                        manager._error = str(exc)
                    self._reply_html(500, "DotUI", "Sign-in failed. Return to DotUI for details.")
                    manager._shutdown_server()
                    manager._emit_status()
                    return

                self._reply_html(200, "DotUI connected", "Spotify is now connected to DotUI. You can close this tab.")
                manager._shutdown_server()
                manager._emit_status()

            def _reply_html(self, status_code: int, title: str, message: str) -> None:
                safe_title = html.escape(title, quote=True)
                safe_message = html.escape(message, quote=True)
                body = (
                    f"<!doctype html><html><head><meta charset='utf-8'><title>{safe_title}</title>"
                    "<style>body{font-family:monospace;background:#111;color:#eee;display:flex;"
                    "align-items:center;justify-content:center;height:100vh;margin:0;}"
                    "main{max-width:420px;padding:24px;border:1px solid #333;}</style></head>"
                    f"<body><main><h2>{safe_title}</h2><p>{safe_message}</p></main></body></html>"
                ).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Pragma", "no-cache")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
                self.end_headers()
                self.wfile.write(body)

        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), CallbackHandler)
        except OSError as exc:
            with self._lock:
                self._error = f"Could not bind 127.0.0.1:{port}: {exc}"
            self._emit_status()
            raise SpotifyAuthError(self._error) from exc

        actual_port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{actual_port}/callback"

        with self._lock:
            self._server = server
            self._pending_state = state
            self._pending_verifier = verifier
            self._pending_redirect_uri = redirect_uri
            self._authorizing = True
            self._error = ""
            timer = threading.Timer(LOGIN_TIMEOUT_SEC, self._on_login_timeout)
            timer.daemon = True
            self._server_timer = timer
            timer.start()

        threading.Thread(target=server.serve_forever, daemon=True).start()

        auth_url = f"{SPOTIFY_AUTH_URL}?{urlencode({
            'client_id': cid,
            'response_type': 'code',
            'redirect_uri': redirect_uri,
            'scope': SCOPES,
            'state': state,
            'code_challenge_method': 'S256',
            'code_challenge': challenge,
        })}"
        self._emit_status()
        try:
            self._opener(auth_url)
        except OSError as exc:
            with self._lock:
                self._error = f"Could not open browser: {exc}"
            self._shutdown_server()
            self._emit_status()
            raise SpotifyAuthError(self._error) from exc
        return auth_url

    def _on_login_timeout(self) -> None:
        with self._lock:
            if not self._authorizing:
                return
            self._error = "Sign-in timed out"
        self._shutdown_server()
        self._emit_status()

    def _exchange_code(self, code: str) -> None:
        with self._lock:
            cid = self.effective_client_id()
            verifier = self._pending_verifier
            redirect_uri = self._pending_redirect_uri
        status_code, body = self._token_http(
            SPOTIFY_TOKEN_URL,
            {
                "client_id": cid,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            },
        )
        if status_code != 200 or not body.get("access_token"):
            err = body.get("error_description") or body.get("error") or f"HTTP {status_code}"
            raise SpotifyAuthError(f"Token exchange failed: {err}")

        expires_in = int(body.get("expires_in") or 3600)
        tokens = {
            "access_token": str(body["access_token"]),
            "refresh_token": str(body.get("refresh_token") or ""),
            "expires_at": int(time.time()) + max(60, expires_in),
            "scope": str(body.get("scope") or SCOPES),
            "client_id": cid,
        }
        with self._lock:
            try:
                _atomic_write_json(self._tokens_path, tokens, file_mode=0o600, dir_mode=0o700)
            except OSError as exc:
                self._error = f"Failed to save tokens: {exc}"
                raise SpotifyAuthError(self._error) from exc
            self._tokens = tokens
            self._error = ""

    def get_access_token(self, force_refresh: bool = False, failed_token: str = "") -> str:
        with self._lock:
            token = str(self._tokens.get("access_token") or "")
            expires_at = int(self._tokens.get("expires_at") or 0)
            if not force_refresh and token and expires_at > int(time.time()) + 60:
                return token

        with self._refresh_lock:
            with self._lock:
                token = str(self._tokens.get("access_token") or "")
                expires_at = int(self._tokens.get("expires_at") or 0)
                refresh_token = str(self._tokens.get("refresh_token") or "")
                cid = self.effective_client_id() or str(self._tokens.get("client_id") or "")

                if not force_refresh and token and expires_at > int(time.time()) + 60:
                    return token
                if force_refresh and failed_token and token and token != failed_token:
                    return token

                if not refresh_token or not cid:
                    raise SpotifyAuthError("Not signed in to Spotify Web API")

            status_code, body = self._token_http(
                SPOTIFY_TOKEN_URL,
                {
                    "client_id": cid,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )
            if status_code != 200 or not body.get("access_token"):
                err_code = str(body.get("error") or "")
                if status_code == 400 and err_code == "invalid_grant":
                    self.logout()
                    raise SpotifyAuthError("Spotify session expired — please sign in again")
                err = body.get("error_description") or err_code or f"HTTP {status_code}"
                raise SpotifyAuthError(f"Token refresh failed: {err}")

            expires_in = int(body.get("expires_in") or 3600)
            with self._lock:
                updated = {
                    "access_token": str(body["access_token"]),
                    "refresh_token": str(body.get("refresh_token") or refresh_token),
                    "expires_at": int(time.time()) + max(60, expires_in),
                    "scope": str(body.get("scope") or self._tokens.get("scope") or SCOPES),
                    "client_id": cid,
                }
                try:
                    _atomic_write_json(self._tokens_path, updated, file_mode=0o600, dir_mode=0o700)
                except OSError as exc:
                    self._error = f"Failed to save refreshed tokens: {exc}"
                    raise SpotifyAuthError(self._error) from exc
                self._tokens = updated
                self._error = ""
                return updated["access_token"]

    def logout(self) -> None:
        self._shutdown_server()
        with self._lock:
            self._tokens = {}
            self._error = ""
            safe_unlink(self._tokens_path)
        self._emit_status()

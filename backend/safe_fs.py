#!/usr/bin/env python3
"""Safe filesystem and XDG path validation helpers for DotUI.

Zero external dependencies (Python 3 stdlib only). Validates application-owned
directories with O_NOFOLLOW/dir_fd before changing modes, writing, reading, or
unlinking files so redirected or shared directories are never modified.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import stat
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

APP_DIR_NAME = "dotui"


def sanitize_https_url(value: Any, max_len: int = 1024) -> str:
    """Validate an HTTPS URL, rejecting credentials, IP literals, and local hosts."""
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or len(url) > max_len or re.search(r"[\x00-\x1f\x7f]", url):
        return ""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    if parsed.username is not None or parsed.password is not None:
        return ""
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if (
        not host
        or any(ch.isspace() for ch in host)
        or "." not in host
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal"))
    ):
        return ""
    try:
        ipaddress.ip_address(host)
        return ""
    except ValueError:
        pass
    return url


def xdg_base_dir(env_var: str, default_rel: str) -> Path:
    """Return a validated XDG base directory, ignoring empty or relative values."""
    raw = os.environ.get(env_var, "").strip()
    if raw and "\x00" not in raw:
        candidate = Path(raw)
        if candidate.is_absolute():
            return candidate
    return Path.home() / default_rel


def _forbidden_shared_dirs() -> set[Path]:
    dirs: set[Path] = set()
    for raw in ("/", "/tmp", "/var/tmp", tempfile.gettempdir(), "/etc", "/var", "/usr", "/opt"):
        try:
            dirs.add(Path(raw).resolve())
        except OSError:
            pass
    return dirs


def _forbidden_app_dirs() -> set[Path]:
    dirs = _forbidden_shared_dirs()
    candidates = (
        Path.home(),
        Path.home() / ".config",
        Path.home() / ".local",
        Path.home() / ".local" / "state",
        Path.home() / ".local" / "share",
        Path.home() / ".cache",
        xdg_base_dir("XDG_CONFIG_HOME", ".config"),
        xdg_base_dir("XDG_STATE_HOME", ".local/state"),
        xdg_base_dir("XDG_CACHE_HOME", ".cache"),
        xdg_base_dir("XDG_DATA_HOME", ".local/share"),
    )
    for candidate in candidates:
        try:
            dirs.add(candidate.resolve())
        except OSError:
            pass
    return dirs


def _validate_base_dir(base: Path, create: bool) -> Path | None:
    if (
        "\x00" in str(base)
        or not base.is_absolute()
        or ".." in base.parts
        or base == base.parent
    ):
        raise PermissionError(f"Invalid base directory: {base}")

    forbidden = _forbidden_shared_dirs()
    euid = os.geteuid()

    try:
        os.lstat(base)
    except FileNotFoundError:
        if not create:
            return None
        missing: list[Path] = []
        cur = base
        while True:
            try:
                os.lstat(cur)
                ancestor = cur
                break
            except FileNotFoundError:
                missing.append(cur)
                if cur == cur.parent:
                    raise PermissionError(f"Invalid base directory: {base}")
                cur = cur.parent

        if ancestor == ancestor.parent:
            raise PermissionError(f"Refusing to create directory under root: {base}")

        try:
            anc_fd = os.open(ancestor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as exc:
            raise PermissionError(f"Refusing unsafe ancestor directory: {ancestor}") from exc
        try:
            anc_st = os.fstat(anc_fd)
            if not stat.S_ISDIR(anc_st.st_mode) or anc_st.st_uid != euid or (anc_st.st_mode & stat.S_ISVTX):
                raise PermissionError(f"Refusing shared or unowned ancestor directory: {ancestor}")
            resolved_anc = ancestor.resolve(strict=True)
            if resolved_anc in forbidden:
                raise PermissionError(f"Refusing shared system ancestor directory: {resolved_anc}")
        finally:
            os.close(anc_fd)

        for part_dir in reversed(missing):
            try:
                os.mkdir(part_dir)
            except FileExistsError:
                pass

    try:
        base_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise PermissionError(f"Refusing symlinked or invalid base directory: {base}") from exc

    try:
        st = os.fstat(base_fd)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != euid or (st.st_mode & stat.S_ISVTX):
            raise PermissionError(f"Refusing shared or unowned base directory: {base}")
        resolved_base = base.resolve(strict=True)
        if resolved_base in forbidden:
            raise PermissionError(f"Refusing shared system base directory: {resolved_base}")
        resolved_st = os.stat(resolved_base)
        if (resolved_st.st_dev, resolved_st.st_ino) != (st.st_dev, st.st_ino):
            raise PermissionError(f"Base directory resolution mismatch: {base}")
        return resolved_base
    finally:
        os.close(base_fd)


def open_validated_app_dir(
    path: Path,
    dir_mode: int = 0o700,
    create: bool = True,
    app_dir_name: str = APP_DIR_NAME,
) -> int | None:
    """Validate path.parent and return an open O_DIRECTORY|O_NOFOLLOW fd."""
    path = Path(path)
    if (
        "\x00" in str(path)
        or not path.is_absolute()
        or ".." in path.parts
        or not path.name
        or path.name in (".", "..")
    ):
        raise PermissionError(f"Invalid file path: {path}")

    app_dir = path.parent
    if app_dir == app_dir.parent:
        raise PermissionError(f"Refusing filesystem root as application directory: {app_dir}")

    created_app_dir = False
    expected_resolved_base: Path | None = None

    try:
        lstat_st = os.lstat(app_dir)
    except FileNotFoundError:
        if not create:
            return None
        expected_resolved_base = _validate_base_dir(app_dir.parent, create=True)
        try:
            os.mkdir(app_dir, dir_mode)
            created_app_dir = True
        except FileExistsError:
            created_app_dir = False
    else:
        if stat.S_ISLNK(lstat_st.st_mode) or not stat.S_ISDIR(lstat_st.st_mode):
            raise PermissionError(f"Refusing symlinked or non-directory path: {app_dir}")
        if app_dir.name == app_dir_name:
            expected_resolved_base = _validate_base_dir(app_dir.parent, create=False)
            if expected_resolved_base is None:
                raise PermissionError(f"Missing base directory: {app_dir.parent}")

    try:
        dir_fd = os.open(app_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise PermissionError(f"Refusing symlinked or inaccessible directory: {app_dir}") from exc

    try:
        st = os.fstat(dir_fd)
        euid = os.geteuid()
        if (
            not stat.S_ISDIR(st.st_mode)
            or st.st_uid != euid
            or (st.st_mode & (stat.S_IWOTH | stat.S_ISVTX))
        ):
            raise PermissionError(f"Refusing shared or unowned directory: {app_dir}")

        resolved_app = app_dir.resolve(strict=True)
        if resolved_app in _forbidden_app_dirs():
            raise PermissionError(f"Refusing forbidden directory: {resolved_app}")

        resolved_st = os.stat(resolved_app)
        if (resolved_st.st_dev, resolved_st.st_ino) != (st.st_dev, st.st_ino):
            raise PermissionError(f"Directory resolution mismatch: {app_dir}")

        if expected_resolved_base is not None and resolved_app != expected_resolved_base / app_dir.name:
            raise PermissionError(f"Directory resolved outside expected base: {resolved_app}")

        mode = stat.S_IMODE(st.st_mode)
        if created_app_dir or app_dir.name == app_dir_name:
            if create and mode != dir_mode:
                os.fchmod(dir_fd, dir_mode)
        else:
            if (mode & 0o077) != 0:
                raise PermissionError(f"Refusing non-private directory: {app_dir}")
    except Exception:
        os.close(dir_fd)
        raise

    return dir_fd


def atomic_write_bytes_in_dir_fd(
    dir_fd: int,
    filename: str,
    data: bytes,
    file_mode: int = 0o600,
    tmp_prefix: str = ".dotui-",
) -> None:
    """Atomically write bytes to filename inside an already-validated dir_fd."""
    try:
        target_st = os.lstat(filename, dir_fd=dir_fd)
    except FileNotFoundError:
        target_st = None
    if target_st is not None and not stat.S_ISREG(target_st.st_mode):
        raise PermissionError(f"Refusing non-regular target file: {filename}")

    tmp_name = ""
    tmp_fd = -1
    try:
        for _ in range(32):
            candidate = f"{tmp_prefix}{secrets.token_hex(8)}.tmp"
            try:
                tmp_fd = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    file_mode,
                    dir_fd=dir_fd,
                )
                tmp_name = candidate
                break
            except FileExistsError:
                continue
        if tmp_fd < 0:
            raise OSError("Unable to allocate temporary file")

        os.fchmod(tmp_fd, file_mode)
        with os.fdopen(tmp_fd, "wb") as fh:
            tmp_fd = -1
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        tmp_name = ""
    except Exception:
        if tmp_fd >= 0:
            try:
                os.close(tmp_fd)
            except OSError:
                pass
        if tmp_name:
            try:
                os.unlink(tmp_name, dir_fd=dir_fd)
            except OSError:
                pass
        raise


def atomic_write_json(
    path: Path,
    payload: Any,
    file_mode: int = 0o600,
    dir_mode: int = 0o700,
    tmp_prefix: str = ".dotui-",
    sort_keys: bool = False,
) -> None:
    """Validate path's parent directory and atomically write JSON with strict modes."""
    dir_fd = open_validated_app_dir(path, dir_mode=dir_mode, create=True)
    assert dir_fd is not None
    try:
        raw = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=sort_keys) + "\n").encode("utf-8")
        atomic_write_bytes_in_dir_fd(
            dir_fd,
            path.name,
            raw,
            file_mode=file_mode,
            tmp_prefix=tmp_prefix,
        )
    finally:
        os.close(dir_fd)


def read_json_nofollow(path: Path) -> Any | None:
    """Read a JSON file from a validated directory without following symlinks."""
    try:
        dir_fd = open_validated_app_dir(path, create=False)
    except OSError:
        return None
    if dir_fd is None:
        return None
    fd = -1
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid():
            return None
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = -1
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        os.close(dir_fd)


def safe_unlink(path: Path) -> bool:
    """Unlink a regular user-owned file inside a validated directory without following symlinks."""
    try:
        dir_fd = open_validated_app_dir(path, create=False)
    except OSError:
        return False
    if dir_fd is None:
        return False
    try:
        st = os.lstat(path.name, dir_fd=dir_fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid():
            return False
        os.unlink(path.name, dir_fd=dir_fd)
        return True
    except OSError:
        return False
    finally:
        os.close(dir_fd)

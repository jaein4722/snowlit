"""Per-machine secrets (API keys, the server token, ChatGPT sign-in tokens) in the OS secret store.

macOS Keychain, Windows Credential Manager and the Secret Service on Linux, through the `keyring` package.
Where none works (a headless Linux server, a locked-down machine) they go to `secrets.json` next to
config.json, readable by the user only (0600; on Windows the profile folder is private to the user).

SNOWLIT_SECRET_STORE=file forces the file (tests use it); "keyring" forces the store (errors are not hidden).
Values are strings; Windows limits one credential to 2560 bytes, so long values are split into numbered parts.
Secrets never go into the library folder.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from .storage import retry_sharing_error

SERVICE = "Snowlit"
CHUNK = 1000  # characters per stored part (Windows: 2560 bytes per credential, UTF-16)
_PARTS = "snowlit-parts:"  # marker of a value stored in parts (no NUL: the macOS Keychain drops it)

_backend: object | None = None  # the keyring backend in use, or False for the file


def _file() -> Path:
    from . import config
    return config.config_path().parent / "secrets.json"


def _read_file() -> dict:
    try:
        d = json.loads(retry_sharing_error(_file().read_text, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _write_file(d: dict) -> None:
    p = _file()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        retry_sharing_error(os.replace, tmp, p)
    finally:
        Path(tmp).unlink(missing_ok=True)


_file_lock = threading.Lock()


def _update_file(name: str, value: str | None) -> None:
    """Serialize fallback edits across threads and Snowlit processes (the target itself is replaced)."""
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock, path.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        d = _read_file()
        if d.get(name) != value:
            if value is None:
                d.pop(name, None)
            else:
                d[name] = value
            _write_file(d)
        # Closing the handle releases the OS lock, including on an exception.


def _keyring():
    """The OS store's keyring backend, or None when there is none that works."""
    global _backend
    mode = os.environ.get("SNOWLIT_SECRET_STORE", "auto")
    if mode == "file":
        return None
    if _backend is None:
        try:
            import keyring
            from keyring.backends import fail
            kr = keyring.get_keyring()
            usable = not isinstance(kr, fail.Keyring) and getattr(kr, "priority", 0) >= 1
            if usable and mode == "auto":
                kr.get_password(SERVICE, "probe")  # a store that can't be reached raises here
            _backend = kr if usable else False
        except Exception:
            if mode == "keyring":
                raise
            _backend = False
    return _backend or None


def where() -> str:
    """Where secrets are kept, for the settings screen: "keyring" or "file"."""
    return "keyring" if _keyring() else "file"


def get(name: str) -> str | None:
    kr = _keyring()
    if kr is None:
        return _read_file().get(name)
    try:
        v = kr.get_password(SERVICE, name)
        if v and v.startswith(_PARTS):
            n = int(v[len(_PARTS):])
            parts = [kr.get_password(SERVICE, f"{name}#{i}") for i in range(n)]
            return None if any(p is None for p in parts) else "".join(parts)
        return v
    except Exception:
        return _read_file().get(name)  # the store went away: the file may still hold it


def set(name: str, value: str) -> None:  # noqa: A001 (the module is used as secret_store.set)
    kr = _keyring()
    if kr is not None:
        try:
            _set_in(kr, name, value)
            return
        except Exception:
            if os.environ.get("SNOWLIT_SECRET_STORE") == "keyring":
                raise
            # the store refused (locked, gone): keep it in the file rather than lose it
    _update_file(name, value)


def _set_in(kr, name: str, value: str) -> None:
    old_parts = _part_count(kr, name)
    if len(value) <= CHUNK:
        kr.set_password(SERVICE, name, value)
        n = 0
    else:
        chunks = [value[i:i + CHUNK] for i in range(0, len(value), CHUNK)]
        for i, c in enumerate(chunks):
            kr.set_password(SERVICE, f"{name}#{i}", c)
        kr.set_password(SERVICE, name, f"{_PARTS}{len(chunks)}")
        n = len(chunks)
    for i in range(n, old_parts):
        _delete_quietly(kr, f"{name}#{i}")
    _update_file(name, None)


def delete(name: str) -> None:
    kr = _keyring()
    if kr is not None:
        for i in range(_part_count(kr, name)):
            _delete_quietly(kr, f"{name}#{i}")
        _delete_quietly(kr, name)
    _update_file(name, None)


def _part_count(kr, name: str) -> int:
    try:
        v = kr.get_password(SERVICE, name)
    except Exception:
        return 0
    return int(v[len(_PARTS):]) if v and v.startswith(_PARTS) else 0


def _delete_quietly(kr, name: str) -> None:
    try:
        kr.delete_password(SERVICE, name)
    except Exception:
        pass


def _reset() -> None:
    """Forget the chosen backend (tests)."""
    global _backend
    _backend = None

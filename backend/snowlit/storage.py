"""File-based library that syncs cleanly through Google Drive / Dropbox / Syncthing.

Layout (all plain JSON + PDF, one directory per paper so that two devices
editing different papers never touch the same file):

    <library>/
      folders.json
      papers/<paper_id>/meta.json        bibliographic record + verbatim BibTeX
      papers/<paper_id>/paper.pdf
      papers/<paper_id>/annotations.json user highlights & notes
      papers/<paper_id>/ai/<name>.json    cached AI outputs (summaries, chats, ...)
      papers/<paper_id>/text.json         extracted text (derived, rebuildable)
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import weakref
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from typing import Any

from .i18n import t as tr

_lock = threading.RLock()
# bib/bib_store.py owns these files and fields (it imports this module, so the names are repeated here)
BIB_FILE, ID_FILE = "bib.json", "identity.json"
BIB_CORE = ("raw", "status", "source_url", "is_preprint", "key", "record", "generated", "history", "key_history",
            "render_warnings", "overrides", "versions", "published", "match")
BIB_IDENTIFIERS = ("arxiv_id", "doi")
RESERVED_BLOBS = {"bib", "identity", "meta", "trashed"}
TRASH_DAYS = 30  # deleted papers stay restorable this long (the folder syncs: a delete reaches every device)


def _rmtree(path: Path) -> None:
    def unlock(fn, p, _exc):  # read-only bib files (Windows refuses to delete them)
        try:
            os.chmod(p, 0o600)
            fn(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=unlock) if path.exists() else None
# On-disk layout version, kept in <library>/library.json. 1 = everything in meta.json; 2 = bibliographic data in
# bib.json / identity.json; 3 = bib.json version 3 (the published-version check kept in bib.json).
# A Snowlit that finds a newer format than it knows, or a bib.json / identity.json newer than BIB_VERSION, opens
# the library read-only and says why, so an old copy on another device can never drop fields it doesn't know.
FORMAT = 3
BIB_VERSION = 3  # the newest bib.json / identity.json version this Snowlit reads and writes (bib/bib_store.py)


def _now() -> float:
    return round(time.time(), 3)


RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8)  # seconds; ~1.5 s in all


def atomic_write_json(path: Path, data: Any, *, mkdir: bool = True) -> None:
    if mkdir:
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    _replace(tmp, path)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data)
        _replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def retry_sharing_error(operation, *args, **kwargs):
    """Retry transient PermissionError from a reader, sync client or antivirus holding a file on Windows."""
    for delay in RETRY_DELAYS:
        try:
            return operation(*args, **kwargs)
        except PermissionError:
            time.sleep(delay)
    return operation(*args, **kwargs)


def _replace(tmp: Path, path: Path) -> None:
    try:
        retry_sharing_error(os.replace, tmp, path)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        raise


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def _trash_time(directory: Path) -> int | float | None:
    """Only a readable timestamp establishes the age of a synced trash entry."""
    try:
        marker = read_json(directory / "trashed.json")
    except OSError:
        return None
    at = marker.get("at") if isinstance(marker, dict) else None
    if type(at) is int or (type(at) is float and math.isfinite(at)):
        return at if at >= 0 else None
    return None


PAPER_ID = re.compile(r"p_[a-f0-9]{12}")


class LibraryReadOnly(ValueError):
    pass


def check_id(pid: str) -> str:
    if not PAPER_ID.fullmatch(pid or ""):
        raise KeyError(pid)
    return pid


class _PaperLock:
    def __init__(self, directory: Path):
        self.directory = directory
        self.lock = threading.RLock()
        self.revision = 0

    @contextmanager
    def hold(self, expected: int | None = None):
        with self.lock:
            if expected is not None and expected != self.revision:
                if not self.directory.is_dir():
                    raise KeyError(self.directory.name)
                raise ValueError(tr("library.paperChanged"))
            yield self


# A settings change can reopen a root while a request still holds the previous Library.
_paper_locks = weakref.WeakValueDictionary()
_locks_guard = threading.Lock()
_key_lock = threading.RLock()


class Library:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.key_lock = _key_lock
        self.bib_readonly_files = True
        self.format = 1
        self.read_only_reason = None
        self._cache: dict[str, tuple[tuple, dict]] = {}
        self.unmigrated: list[str] = []  # papers the format 3 migration found without bib.json / identity.json
        self.scan_versions()
        if not self.read_only:
            (self.root / "papers").mkdir(parents=True, exist_ok=True)
            if not (self.root / "folders.json").exists():
                atomic_write_json(self.root / "folders.json", {"folders": []})

    def scan_versions(self, areas=("papers", "trash")) -> None:
        """Preflight every paper before library-wide maintenance makes its first change."""
        from .bib import bib_store
        self._read_format()
        if self.read_only:
            return
        for area in areas:
            for d in self._directories(area):
                reason = (bib_store.version_problem(self, d) if self._paper_meta(d)
                          else bib_store.missing_meta(self, d))
                if reason:
                    self.read_only_reason = reason
                    return

    def _paper_lock(self, pid: str) -> _PaperLock:
        directory = self.pdir(pid)
        with _locks_guard:
            lock = _paper_locks.get(directory)
            if lock is None:
                lock = _paper_locks[directory] = _PaperLock(directory)
            return lock

    def locked(self, pid: str):
        """Hold across a paper read, change and save, never across await. Take key_lock last when needed."""
        return self._paper_lock(pid).hold()

    def pending(self, pid: str):
        """Capture before async work. Enter on completion to discard results after trash or PDF replacement."""
        lock = self._paper_lock(pid)
        with lock.hold():
            if not lock.directory.is_dir():
                raise KeyError(pid)
            return lock.hold(lock.revision)

    @property
    def read_only(self) -> bool:
        return self.read_only_reason is not None

    def _read_format(self) -> None:
        marker = self.root / "library.json"
        if marker.exists():
            data = read_json(marker)
            fmt = data.get("format") if isinstance(data, dict) else None
            if type(fmt) is not int or fmt < 1:
                self.read_only_reason = tr("library.invalidFile", file=marker.name)
            elif fmt > FORMAT:
                self.read_only_reason = tr("library.newerFormat", format=fmt)
            else:
                self.format = fmt

    def check_writable(self, directory: Path | None = None, *, creating: bool = False) -> None:
        """Preflight the marker and both companion versions before touching any paper file."""
        if not self.read_only:
            self._read_format()
        if not self.read_only and directory is not None:
            from .bib import bib_store
            if not directory.is_dir() or (not creating and not self._paper_meta(directory)):
                raise KeyError(directory.name)
            reason = bib_store.version_problem(self, directory, creating=creating)
            if reason:
                self.read_only_reason = reason
            elif not creating and (incomplete := bib_store.incomplete_paper(self, directory)):
                raise LibraryReadOnly(incomplete)  # this paper only: the rest of the library stays writable
        if self.read_only:
            raise LibraryReadOnly(self.read_only_reason)

    def can_cache(self, pid: str) -> bool:
        """A derived result can still be served when its cache cannot be written."""
        try:
            self.check_writable(self.pdir(pid))
        except (LibraryReadOnly, OSError):
            return False
        return True

    @staticmethod
    def _paper_meta(d: Path) -> dict | None:
        meta = read_json(d / "meta.json")
        return meta if isinstance(meta, dict) and meta.get("id") == d.name else None

    def paper_dirs(self, area: str = "papers"):
        """Only canonical paper directories belong to the library. Sync conflict copies stay untouched."""
        return (d for d in self._directories(area) if self._paper_meta(d))

    def _directories(self, area: str):
        return (d for d in (self.root / area).glob("p_*") if PAPER_ID.fullmatch(d.name) and d.is_dir())

    def set_format(self, fmt: int) -> None:
        self.check_writable()
        atomic_write_json(self.root / "library.json", {"format": fmt})
        self.format = fmt

    # ---------------- folders ----------------
    def folders(self) -> list[dict]:
        return read_json(self.root / "folders.json", {"folders": []}).get("folders", [])

    def _save_folders(self, folders: list[dict]) -> None:
        self.check_writable()
        atomic_write_json(self.root / "folders.json", {"folders": folders})

    def create_folder(self, name: str, parent: str | None = None) -> dict:
        with _lock:
            fs = self.folders()
            if parent and not any(f["id"] == parent for f in fs):
                raise KeyError(parent)
            f = {"id": "f_" + uuid.uuid4().hex[:10], "name": name.strip() or tr("library.newFolder"),
                 "parent": parent, "created_at": _now()}
            fs.append(f)
            self._save_folders(fs)
            return f

    def update_folder(self, fid: str, *, name: str | None = None, parent: str | None | object = ...) -> dict:
        with _lock:
            fs = self.folders()
            f = next((x for x in fs if x["id"] == fid), None)
            if not f:
                raise KeyError(fid)
            if name is not None:
                f["name"] = name.strip() or f["name"]
            if parent is not ...:
                # forbid cycles
                p = parent
                while p:
                    if p == fid:
                        raise ValueError(tr("library.folderIntoItself"))
                    p = next((x.get("parent") for x in fs if x["id"] == p), None)
                f["parent"] = parent
            self._save_folders(fs)
            return f

    def descendants(self, fid: str) -> set[str]:
        fs = self.folders()
        out, stack = {fid}, [fid]
        while stack:
            cur = stack.pop()
            for f in fs:
                if f.get("parent") == cur and f["id"] not in out:
                    out.add(f["id"])
                    stack.append(f["id"])
        return out

    def delete_folder(self, fid: str) -> None:
        """Delete a folder and its subfolders. Papers are kept (just unfiled from them)."""
        with _lock, ExitStack() as locks:
            gone = self.descendants(fid)
            affected = []
            # Use the same sorted lock order as operations touching two papers. Keep the
            # preflight and the edits together so concurrent paper updates cannot be lost.
            for d in sorted(self.paper_dirs()):
                locks.enter_context(self.locked(d.name))
                if not d.is_dir():
                    continue
                p = self.get(d.name)
                if set(p.get("folders", [])) & gone:
                    self.check_writable(d)
                    affected.append(p)
            self._save_folders([f for f in self.folders() if f["id"] not in gone])
            for p in affected:
                p["folders"] = [x for x in p["folders"] if x not in gone]
                self.save_meta(p)

    # ---------------- papers ----------------
    def pdir(self, pid: str) -> Path:
        return self.root / "papers" / check_id(pid)

    # Bibliographic data lives in bib.json / identity.json, written only by bib/bib_store.py. Reading
    # merges them into the familiar shape (meta["bib"], meta["arxiv_id"], meta["doi"]); saving meta.json
    # drops those fields, so no code path through save_meta can change bibliographic data.
    def _stamp(self, d: Path) -> tuple | None:
        try:
            mt = (d / "meta.json").stat().st_mtime_ns
        except FileNotFoundError:
            return None
        rest = []
        for name in (BIB_FILE, ID_FILE):
            try:
                rest.append((d / name).stat().st_mtime_ns)
            except FileNotFoundError:
                rest.append(0)
        return (mt, *rest)

    def _compose(self, d: Path) -> dict | None:
        meta = self._paper_meta(d)
        if not meta:
            return None
        # bib.json / identity.json are the only truth; whatever meta.json says about them is ignored
        core = read_json(d / BIB_FILE) or {}
        core = core if isinstance(core, dict) else {}
        self._saw(d, core)
        state = {k: v for k, v in (meta.get("bib") or {}).items() if k not in BIB_CORE}
        meta["bib"] = {"raw": "", "status": "unresolved", "is_preprint": False} | state | \
            {k: v for k, v in core.items() if k in BIB_CORE}
        if "published" not in core and any(state.get(k) for k in ("upgrade", "upgrade_error", "upgrade_checked_at")):
            # a paper the format 3 migration could not bring over (its bib files were missing) keeps 0.2's
            # published-version state in meta.json: read it in the current shape (the next write stores it)
            from .bib.bib_store import _legacy_published
            meta["bib"]["published"] = _legacy_published(state, bool(meta["bib"].get("is_preprint")))
        ident = read_json(d / ID_FILE) or {}
        ident = ident if isinstance(ident, dict) else {}
        self._saw(d, ident)
        for k in BIB_IDENTIFIERS:
            meta[k] = ident.get(k, "")
        # where each identifier came from (bib_store.ID_SOURCES); None: written before 0.3.0, which didn't say
        meta["id_from"] = ident.get("from")
        # the paper's own title, for lookups; the displayed `title` comes from the entry (bib_store._apply)
        meta["id_title"] = ident.get("title", "")
        return meta

    def _saw(self, d: Path, data: dict) -> None:
        """A bib.json / identity.json read now (e.g. synced in mid-session) that a newer Snowlit wrote makes the
        library read-only with its reason, as the scan at opening would have; the paper is still read."""
        version = data.get("version", 1) if data else 1
        if not self.read_only and (type(version) is not int or version > BIB_VERSION):
            where = f"{d.relative_to(self.root).as_posix()} ({version})"
            self.read_only_reason = tr("library.newerFormat", format=where)

    def papers(self) -> list[dict]:
        out = []
        for d in self._directories("papers"):
            stamp = self._stamp(d)
            if stamp is None:
                continue
            c = self._cache.get(d.name)
            if c and c[0] == stamp:
                out.append(copy.deepcopy(c[1]))
                continue
            meta = self._compose(d)
            if meta:
                self._cache[d.name] = (stamp, meta)
                out.append(copy.deepcopy(meta))
        out.sort(key=lambda p: -p.get("added_at", 0))
        return out

    def get(self, pid: str) -> dict:
        with self.locked(pid):
            meta = self._compose(self.pdir(pid))
            if not meta:
                raise KeyError(pid)
            return meta

    def forget(self, pid: str) -> None:
        self._cache.pop(pid, None)

    def save_meta(self, meta: dict) -> dict:
        with self.locked(meta["id"]):
            d = self.pdir(meta["id"])
            self.check_writable(d)
            return self._save_meta_at(d, meta)

    def _save_meta_at(self, d: Path, meta: dict) -> dict:
        meta["updated_at"] = _now()
        out = dict(meta)
        out["bib"] = {k: v for k, v in (meta.get("bib") or {}).items() if k not in BIB_CORE}
        for k in BIB_IDENTIFIERS:
            out.pop(k, None)
        out.pop("id_from", None)
        out.pop("id_title", None)
        atomic_write_json(d / "meta.json", out, mkdir=False)
        self.forget(meta["id"])
        return meta

    def create_paper(self, meta: dict, pdf: bytes | None) -> dict:
        self.check_writable()
        pid = "p_" + uuid.uuid4().hex[:12]
        base = {
            "id": pid, "title": "", "authors": [], "year": "", "venue": "", "abstract": "",
            "arxiv_id": "", "doi": "", "id_from": {}, "id_title": "", "url": "", "folders": [], "tags": [],
            "added_at": _now(), "has_pdf": pdf is not None,
            "bib": {"raw": "", "status": "unresolved", "source_url": "", "is_preprint": False,
                    "checked_at": 0, "candidate": None},
        }
        base.update({k: v for k, v in meta.items() if k in base and k != "id" and v not in (None, "")})
        d = self.pdir(pid)
        with self.locked(pid), tempfile.TemporaryDirectory(prefix=".import-", dir=d.parent) as work:
            # A crash can leave a staging directory, but never an incomplete canonical paper.
            stage = Path(work) / pid
            stage.mkdir()  # the published paper inherits the usual library directory permissions
            if pdf is not None:
                atomic_write_bytes(stage / "paper.pdf", pdf)
            from .bib import bib_store  # the one writer of bib.json / identity.json (imports this module)
            bib_store.init_paper(self, base, directory=stage)
            self._save_meta_at(stage, base)
            self.check_writable()
            stage.rename(d)
            return base

    def attach_pdf(self, pid: str, pdf: bytes) -> dict:
        from .equations import retained_edits
        with self.locked(pid) as paper:
            d = self.pdir(pid)
            self.check_writable(d)
            saved = self.read_blob(pid, "ai/equations")
            edits = retained_edits(saved, d / "paper.pdf", pdf) if saved else []
            atomic_write_bytes(d / "paper.pdf", pdf)
            paper.revision += 1
            for name in ("text", "references", "equations", "ai/translate_blocks",
                         "ai/translated_pdf", "ai/summary3", "ai/summary", "ai/highlights"):
                self._blob_path(pid, name).unlink(missing_ok=True)
            for name in self.DERIVED_FILES:
                self.derived_path(pid, name).unlink(missing_ok=True)
            if saved is not None:
                if not edits:
                    self._blob_path(pid, "ai/equations").unlink(missing_ok=True)
                elif edits != saved.get("items"):
                    self.write_blob(pid, "ai/equations", {**saved, "items": edits})
            meta = self.get(pid)
            meta["has_pdf"] = True
            return self.save_meta(meta)

    def delete_paper(self, pid: str, permanent: bool = False) -> None:
        """Move a paper to <library>/trash (restorable for TRASH_DAYS), or remove it for good."""
        with self.locked(pid) as paper, self.key_lock:
            src = self.pdir(pid)
            self.check_writable(src)
            if permanent:
                _rmtree(src)
            elif src.exists():
                dst = self.root / "trash" / check_id(pid)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    self.check_writable(dst)
                    raise ValueError(tr("library.restoreExists"))
                atomic_write_json(src / "trashed.json", {"at": _now()}, mkdir=False)
                shutil.move(str(src), str(dst))
            paper.revision += 1
            self.forget(pid)

    def trashed(self) -> list[dict]:
        out = []
        for d in self.paper_dirs("trash"):
            meta = self._compose(d) if d.is_dir() else None
            if meta:
                meta["trashed_at"] = _trash_time(d) or 0
                out.append(meta)
        return sorted(out, key=lambda m: -m["trashed_at"])

    def restore_paper(self, pid: str) -> dict:
        from .bib import bib_store
        with self.locked(pid), self.key_lock:
            self.check_writable()
            src, dst = self.root / "trash" / check_id(pid), self.pdir(pid)
            self.check_writable(src)
            if dst.exists():
                raise ValueError(tr("library.restoreExists"))
            old = bib_store.entry_key(self._compose(src)["bib"])
            key = bib_store.unique_key(self, old, pid) if old else None
            shutil.move(str(src), str(dst))
            self.forget(pid)
            try:
                meta = self.get(pid)
                if key != old and key:
                    meta = bib_store.rename_key(self, pid, key)
                    meta["key_renamed"] = {"from": old, "to": key}
                (dst / "trashed.json").unlink(missing_ok=True)
            except Exception:
                shutil.move(str(dst), str(src))
                self.forget(pid)
                raise
            return meta

    def purge_trash(self, pid: str | None = None, days: int = TRASH_DAYS) -> int:
        """Remove one trashed paper now, or every one trashed more than `days` ago."""
        if pid is None:
            self.scan_versions(("trash",))
        self.check_writable()
        gone = 0
        cutoff = time.time() - days * 86400
        for d in self.paper_dirs("trash"):
            with self.locked(d.name), self.key_lock:
                if not d.exists():
                    continue
                if pid is None:
                    at = _trash_time(d)
                    if at is None or at >= cutoff:
                        continue
                if pid is None or d.name == pid:
                    self.check_writable(d)
                    _rmtree(d)
                    gone += 1
        return gone

    def pdf_path(self, pid: str) -> Path:
        return self.pdir(pid) / "paper.pdf"

    # ---------------- per-paper JSON blobs ----------------
    def read_blob(self, pid: str, name: str, default: Any = None) -> Any:
        return read_json(self._blob_path(pid, name), default)

    def write_blob(self, pid: str, name: str, data: Any) -> None:
        with self.locked(pid):
            self.check_writable(self.pdir(pid))
            path = self._blob_path(pid, name)
            parent = self.pdir(pid)
            for part in path.parent.relative_to(parent).parts:
                parent = parent / part
                parent.mkdir(exist_ok=True)  # never recreate a missing paper root
            atomic_write_json(path, data, mkdir=False)

    def cache_blob(self, pid: str, name: str, data: Any) -> None:
        """A read has its result already. Losing the optional cache only costs a future recomputation."""
        with suppress(LibraryReadOnly, OSError):
            self.write_blob(pid, name, data)

    def cache_derived_file(self, pid: str, name: str, data: bytes, index: str, meta: dict) -> bool:
        """Publish the cache index last, so it can never describe a partially updated pair."""
        with self.locked(pid), suppress(LibraryReadOnly, OSError):
            self.check_writable(self.pdir(pid))
            self._blob_path(pid, index).unlink(missing_ok=True)
            self.write_bytes(pid, name, data)
            self.write_blob(pid, index, meta)
            return True
        return False

    def _blob_path(self, pid: str, name: str) -> Path:
        if not re.fullmatch(r"[a-z0-9_-]+(?:/[a-z0-9_-]+)*", name) or len(name) > 80 or name in RESERVED_BLOBS:
            raise ValueError(name)
        return self.pdir(pid) / f"{name}.json"

    # ---------------- per-paper derived files, readable outside Snowlit (the translations) ----------------
    DERIVED_FILES = {"translation.md", "translation.pdf"}

    def read_text(self, pid: str, name: str) -> str | None:
        p = self.derived_path(pid, name)
        return p.read_text(encoding="utf-8") if p.exists() else None

    def write_text(self, pid: str, name: str, text: str) -> None:
        self.write_bytes(pid, name, text.encode("utf-8"))  # "\n" line ends on every OS

    def write_bytes(self, pid: str, name: str, data: bytes) -> None:
        with self.locked(pid):
            self.check_writable(self.pdir(pid))
            p = self.derived_path(pid, name)
            atomic_write_bytes(p, data)

    def derived_path(self, pid: str, name: str) -> Path:
        if name not in self.DERIVED_FILES:
            raise ValueError(name)
        return self.pdir(pid) / name

    def find_duplicate(self, *, arxiv_id: str = "", doi: str = "", norm: str = "") -> dict | None:
        from .bib.bibtex import norm_title
        for p in self.papers():
            if arxiv_id and p.get("arxiv_id") == arxiv_id:
                return p
            rec_doi = ((p.get("bib") or {}).get("record") or {}).get("doi") or ""
            if doi and doi.lower() in (p.get("doi", "").lower(), rec_doi.lower()):  # the paper's, or its record's
                return p
            if norm and len(norm) > 20 and norm_title(p.get("title", "")) == norm:
                return p
        return None

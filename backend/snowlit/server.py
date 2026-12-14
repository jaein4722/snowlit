"""Snowlit HTTP API + static reader UI."""
from __future__ import annotations

import base64
import hmac
import os
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
import json
import threading
import time
import unicodedata

from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, review, service, usage
from .ai import features as ai
from .ai import chatgpt, decisions
from .ai import catalog
from .ai.providers import Msg, ProviderError, make_provider, preview
from .bib.bibtex import _UNICODE_LETTERS, parse_entry
from .storage import Library, LibraryReadOnly, check_id
from . import i18n
from .i18n import t as tr

WEB_DIR = Path(config.env("WEB") or Path(__file__).resolve().parent / "web")

def _version() -> str:
    """The installed package's version (pyproject.toml), also inside the desktop app's bundle."""
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("snowlit")
    except PackageNotFoundError:
        return "unknown"


class Shown(JSONResponse):
    """JSON with stored messages (a failed lookup in bib.json, i18n.stored()) turned into text in the reader's
    language."""
    def render(self, content) -> bytes:
        return super().render(i18n.present(content))


app = FastAPI(title="Snowlit", version=_version(), default_response_class=Shown)
LOCAL_ORIGIN = r"(?:chrome-extension://[a-p]{32}|moz-extension://[0-9a-fA-F-]+|https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?)"
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=LOCAL_ORIGIN,
    allow_methods=["*"], allow_headers=["*"],
)

_state: dict = {}
_state_lock = threading.RLock()


def cfg() -> dict:
    with _state_lock:
        if "cfg" not in _state:
            _state["cfg"] = config.runtime(config.load_stored(), **_state.get("overrides", {}))
        return _state["cfg"]


def lib() -> Library:
    from .bib import bib_store
    with _state_lock:
        c = cfg()
        root = c["library_dir"]
        if _state.get("lib_root") == root and not _state["lib"].read_only:
            return _state["lib"]
        candidate = Library(root)
        candidate.bib_readonly_files = bool(c.get("bib_readonly_files", True))
        if candidate.read_only:
            return candidate  # an incomplete sync may be repaired by the next request
        try:
            bib_store.migrate(candidate)
        except Exception as exc:
            candidate.read_only_reason = tr("library.migrationFailed", error=exc)
            return candidate
        # Maintenance is best effort. A busy file must not take the reader offline.
        try:
            candidate.purge_trash()
        except (OSError, ValueError):
            pass
        try:
            service.rerender_all(candidate, c)
        except (OSError, ValueError):
            pass
        _state.update(lib=candidate, lib_root=root)
        return candidate


LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


@app.middleware("http")
async def guard(request: Request, call_next):
    # Messages in the reader's language: the UI says which (X-Snowlit-Lang), a browser by Accept-Language.
    i18n.set_language(i18n.pick(request.headers.get("x-snowlit-lang"))
                      or i18n.pick(request.headers.get("accept-language")) or "ko")
    path = request.url.path
    if path.startswith("/api") and request.method != "OPTIONS":
        if request.method != "GET":
            origin = request.headers.get("origin")
            own = f"{request.url.scheme}://{request.url.netloc}"
            if origin is not None and origin != own and not re.fullmatch(LOCAL_ORIGIN, origin):
                return JSONResponse({"detail": tr("server.foreignOrigin")}, status_code=403)
            media = request.headers.get("content-type", "").partition(";")[0].strip().lower()
            has_body = request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers
            upload = request.method == "POST" and (path == "/api/import/upload"
                        or re.fullmatch(r"/api/papers/[^/]+/pdf", path))
            if (media or has_body) and media != "application/json" and not (upload and media == "multipart/form-data"):
                return JSONResponse({"detail": tr("server.contentType")}, status_code=415)
        token = cfg()["server"].get("token") or ""
        if token:
            got = (request.headers.get("x-snowlit-token") or request.headers.get("x-folio-token")  # pre-rename extension
                   or request.query_params.get("token") or "")
            if not hmac.compare_digest(got, token):
                return JSONResponse({"detail": tr("server.tokenRequired")}, status_code=401)
        else:
            # No token => local-only mode. Block DNS-rebinding and LAN access.
            host = (request.headers.get("host") or "").rsplit(":", 1)[0]
            if host not in LOCAL_HOSTS:
                return JSONResponse({"detail": tr("server.remoteNeedsToken")},
                                    status_code=403)
    return await call_next(request)


@app.exception_handler(KeyError)
async def missing_item(request, exc):
    return JSONResponse({"detail": tr("server.notFound")}, status_code=404)


@app.exception_handler(LibraryReadOnly)
async def library_read_only(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


def _err(e: Exception):
    if isinstance(e, LibraryReadOnly):
        raise e
    if isinstance(e, KeyError):
        raise HTTPException(404, tr("server.notFound"))
    if isinstance(e, (ValueError, ProviderError)):
        raise HTTPException(400, str(e))
    raise HTTPException(502, f"{type(e).__name__}: {e}")


# ---------------- health / settings ----------------
@app.get("/api/health")
def health():
    library = lib()
    return {"ok": True, "version": app.version, "library": str(library.root),
            "read_only": library.read_only, "read_only_reason": library.read_only_reason,
            # papers the format 3 migration could not bring over (bib.json and identity.json missing)
            "unmigrated": list(library.unmigrated)}


@app.get("/api/settings")
def get_settings():
    return config.masked(cfg())


@app.put("/api/settings")
async def put_settings(request: Request):
    upd = await request.json()
    old = cfg()
    try:
        new = config.apply_update(old, upd)
    except ValueError as e:
        _err(e)
    overrides = _state.get("overrides", {})
    config.save(new, **overrides)
    new = config.runtime(new, **overrides)
    _state["cfg"] = new
    style = any(new.get(k) != old.get(k) for k in service.STYLE_KEYS)
    mode = new.get("bib_readonly_files") != old.get("bib_readonly_files")
    if style or mode:
        library = lib()
        try:
            library.check_writable()
            if mode:
                from .bib import bib_store
                bib_store.set_readonly_files(library, bool(new["bib_readonly_files"]))
            if style:
                service.rerender_all(library, new)
        except LibraryReadOnly:
            pass  # per-machine settings were saved; a newer library cannot be re-rendered
    return config.masked(new)


# ---------------- folders ----------------
class FolderIn(BaseModel):
    name: str
    parent: str | None = None


@app.get("/api/folders")
def folders():
    return lib().folders()


@app.post("/api/folders")
def create_folder(f: FolderIn):
    try:
        return lib().create_folder(f.name, f.parent)
    except Exception as e:
        _err(e)


@app.patch("/api/folders/{fid}")
async def patch_folder(fid: str, request: Request):
    body = await request.json()
    try:
        kw = {}
        if "name" in body:
            kw["name"] = body["name"]
        if "parent" in body:
            kw["parent"] = body["parent"]
        return lib().update_folder(fid, **kw)
    except Exception as e:
        _err(e)


@app.delete("/api/folders/{fid}")
def delete_folder(fid: str):
    lib().delete_folder(fid)
    return {"ok": True}


# ---------------- papers ----------------
def _summary(p: dict) -> dict:
    b = p.get("bib", {})
    return {k: p.get(k) for k in ("id", "title", "authors", "year", "venue", "arxiv_id", "doi", "folders",
                                 "tags", "added_at", "has_pdf")} | {
        "bib_status": b.get("status", "unresolved"), "bib_key": b.get("key", ""),
        "is_preprint": b.get("is_preprint", False), "has_upgrade": _has_upgrade(b),
        "has_candidate": bool(b.get("candidate")),
        "imported": bool(b.get("imported")),  # kept as written from the user's .bib, not yet found in a source
        "review": _review_summary(b.get("review")),
        # short venue for lists ("ICML", "NeurIPS"), from the dblp record; the full name stays in "venue"
        "venue_short": ((b.get("record") or {}).get("venue_short") or ("arXiv" if b.get("is_preprint") else ""))}


def _has_upgrade(b: dict) -> bool:
    """A preprint whose published version was found (confirmed or a candidate with something to switch to)."""
    pub = b.get("published") or {}
    return bool(b.get("is_preprint") and pub.get("status") in ("confirmed", "candidate") and pub.get("target"))


def _review_summary(rv: dict | None) -> dict | None:
    """What the library row shows of the decision-API review (review.py): its state, and the counts it needs."""
    if not rv:
        return None
    return {"state": rv.get("state"), "found_by": rv.get("found_by", ""), "score": rv.get("score"),
            "candidates": len(rv.get("candidates") or [])} | (
        {"lookup_error": rv["lookup_error"]} if rv.get("lookup_error") else {})  # why a source couldn't be asked


@app.get("/api/papers")
def list_papers(folder: str | None = None, q: str = "", include_sub: bool = True, unfiled: bool = False):
    L = lib()
    ps = L.papers()
    if unfiled:
        valid = {f["id"] for f in L.folders()}
        ps = [p for p in ps if not (set(p.get("folders", [])) & valid)]
    elif folder:
        ids = L.descendants(folder) if include_sub else {folder}
        ps = [p for p in ps if set(p.get("folders", [])) & ids]
    if q:
        words = _fold(q).split()
        ps = [p for p, hay in ((p, _searchable(p)) for p in ps) if all(w in hay for w in words)]
    return [_summary(p) for p in ps]


def _fold(s: str) -> str:
    """Lower case without accents or width variants, so "Schölkopf" and "scholkopf" find each other (and "Łukasz",
    "Weiß" find "lukasz", "weiss": letters with no decomposition are spelled out first)."""
    s = unicodedata.normalize("NFKD", (s or "").translate(_UNICODE_LETTERS))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _searchable(p: dict) -> str:
    """What the library search looks in: title, authors, venue (full and short), year, cite key, DOI, arXiv id, tags."""
    b = p.get("bib", {})
    rec = b.get("record") or {}  # a preprint's published DOI is in its record, not in the paper's own identifiers
    parts = [p.get("title", ""), " ".join(p.get("authors", [])), p.get("venue", ""), rec.get("venue_short", ""),
             str(p.get("year", "") or ""), b.get("key", ""), p.get("doi", ""), p.get("arxiv_id", ""),
             rec.get("doi", ""), rec.get("eprint", ""), " ".join(p.get("tags", []))]
    return _fold(" ".join(x for x in parts if isinstance(x, str)))


@app.get("/api/papers/{pid}")
def get_paper(pid: str):
    try:
        return lib().get(pid)
    except Exception as e:
        _err(e)


@app.patch("/api/papers/{pid}")
async def patch_paper(pid: str, request: Request):
    body = await request.json()
    L = lib()
    with L.locked(pid):
        try:
            meta = L.get(pid)
        except Exception as e:
            _err(e)
        # a title the user enters is the paper's own (lookups search with it); the editor sends the paper's own
        # title back unchanged, which neither takes over its source nor replaces the title shown (that follows
        # the entry)
        own = meta.get("id_title") or meta.get("title")
        title = body.get("title") if "title" in body and body.get("title") != own else None
        for k in ("folders", "tags", "title", "authors", "year"):
            if k in body and (k != "title" or title is not None):
                meta[k] = body[k]
        L.save_meta(meta)
        if "arxiv_id" in body or "doi" in body or title is not None:  # identifiers: through bib_store only
            from .bib import bib_store
            bib_store.set_identifiers(L, meta, source="user", arxiv_id=body.get("arxiv_id"), doi=body.get("doi"),
                                      title=title)
        return meta


@app.delete("/api/papers/{pid}")
def delete_paper(pid: str):
    """To the trash (restorable for 30 days)."""
    try:
        lib().delete_paper(pid)
    except Exception as e:
        _err(e)
    return {"ok": True}


class BatchIn(BaseModel):
    action: str  # trash | restore | purge | add_folder | remove_folder
    ids: list[str]
    folder: str | None = None


def _batch_dir(L, action: str, pid: str):
    return L.root / "trash" / pid if action in ("restore", "purge") else L.pdir(pid)


def _batch_one(L, action: str, pid: str, folder: str | None) -> dict | None:
    """One paper, read and changed under its lock. KeyError: it is gone (trashed, deleted or never there).
    Returns the {from, to} pair when a restore had to give the paper a new citation key."""
    check_id(pid)  # never an empty or odd id: purge_trash("") would empty the old trash
    if action == "trash":
        with L.locked(pid):
            L.delete_paper(pid)  # a missing paper raises KeyError; its folder is never recreated
    elif action == "restore":
        return L.restore_paper(pid).get("key_renamed")
    elif action == "purge":
        if not L.purge_trash(pid):
            raise KeyError(pid)
    else:
        with L.locked(pid):  # fresh data, so a concurrent edit of the same paper is not lost
            meta = L.get(pid)
            old = meta.get("folders", [])
            fs = (old if folder in old else [*old, folder]) if action == "add_folder" else [f for f in old if f != folder]
            if fs != old:  # unchanged papers are not rewritten
                meta["folders"] = fs
                L.save_meta(meta)


@app.post("/api/papers/batch")
def papers_batch(body: BatchIn):
    """One action on several papers: each is tried; papers gone meanwhile are skipped, failures listed, and
    neither stops the rest. A read-only library (or paper) refuses the whole action before anything is written."""
    L = lib()
    if body.action not in ("trash", "restore", "purge", "add_folder", "remove_folder"):
        raise HTTPException(400, tr("server.badAction", action=body.action))
    if body.action in ("add_folder", "remove_folder") and not any(f["id"] == body.folder for f in L.folders()):
        raise HTTPException(404, tr("server.notFound"))
    ids = list(dict.fromkeys(body.ids))
    L.check_writable()  # LibraryReadOnly: 409 with the reason
    for pid in ids:  # preflight every paper's files, so a newer one refuses the action before the first write
        try:
            d = _batch_dir(L, body.action, check_id(pid))
            if d.is_dir():
                L.check_writable(d)
        except KeyError:
            pass  # gone: skipped below
    ok, skipped, failed, renamed = [], [], [], []
    for pid in ids:
        try:
            if rk := _batch_one(L, body.action, pid, body.folder):
                renamed.append({"id": pid} | rk)  # a cited key changed: the reader must be told
            ok.append(pid)
        except KeyError:
            skipped.append(pid)
        except Exception as e:  # noqa: BLE001 - reported per paper
            failed.append({"id": pid, "message": str(e) or type(e).__name__})
    return {"ok": ok, "skipped": skipped, "failed": failed, "renamed": renamed}


@app.get("/api/trash")
def trash_list():
    return [_summary(p) | {"trashed_at": p["trashed_at"]} for p in lib().trashed()]


@app.post("/api/trash/{pid}/restore")
def trash_restore(pid: str):
    try:
        meta = lib().restore_paper(pid)
        return _summary(meta) | ({"key_renamed": meta["key_renamed"]} if "key_renamed" in meta else {})
    except Exception as e:
        _err(e)


@app.delete("/api/trash/{pid}")
def trash_purge(pid: str):
    try:
        lib().purge_trash(pid)
    except Exception as e:
        _err(e)
    return {"ok": True}


@app.get("/api/papers/{pid}/pdf")
def get_pdf(pid: str):
    try:
        p = lib().pdf_path(pid)
    except Exception as e:
        _err(e)
    if not p.exists():
        raise HTTPException(404, tr("server.noPdf"))
    return FileResponse(p, media_type="application/pdf")


@app.post("/api/papers/{pid}/pdf")
async def attach_pdf(pid: str, file: UploadFile = File(...)):
    data = await file.read()
    if data[:4] != b"%PDF":
        raise HTTPException(400, tr("import.notPdf"))
    try:
        return lib().attach_pdf(pid, data)
    except Exception as e:
        _err(e)


# ---------------- import ----------------
class ImportIn(BaseModel):
    query: str
    folder: str | None = None


@app.post("/api/import")
async def import_query(body: ImportIn):
    try:
        return await service.import_query(lib(), cfg(), body.query, body.folder)
    except Exception as e:
        _err(e)


@app.post("/api/import/upload")
async def import_upload(file: UploadFile = File(...), folder: str | None = Form(None)):
    data = await file.read()
    try:
        return await service.import_pdf(lib(), cfg(), data, folder or None)
    except Exception as e:
        _err(e)


# ---------------- bibtex ----------------
@app.post("/api/papers/{pid}/bib/resolve")
async def bib_resolve(pid: str, fresh: bool = False):
    try:  # fresh: "Look up again from scratch", dropping a record the user chose
        return await service.resolve_bib(lib(), cfg(), pid, fresh=fresh)
    except Exception as e:
        _err(e)


class BibIn(BaseModel):
    raw: str
    use_raw_key: bool = False  # True: take the key written in the pasted BibTeX


class KeyIn(BaseModel):
    key: str


class FieldIn(BaseModel):
    field: str
    value: str | list[str] | None = None  # None takes the correction back


@app.put("/api/papers/{pid}/bib/field")
def bib_field(pid: str, body: FieldIn):
    """The user corrects one field of a fetched entry (kept apart from the record, survives re-lookups)."""
    L, C = lib(), cfg()
    try:
        with L.locked(pid):
            meta = service.apply_edit(L, C, L.get(pid), service.UserEdit(body.field, body.value))
            return L.save_meta(meta)
    except Exception as e:
        _err(e)


@app.put("/api/papers/{pid}/bib")
def bib_put(pid: str, body: BibIn):
    L, C = lib(), cfg()
    try:
        with L.locked(pid):
            meta = L.get(pid)
            meta = service.apply_paste(L, C, meta, service.UserPaste(body.raw, body.use_raw_key))
            return L.save_meta(meta)
    except Exception as e:
        _err(e)


@app.put("/api/papers/{pid}/bib/key")
def bib_rename_key(pid: str, body: KeyIn):
    try:
        return service.rename_key(lib(), pid, body.key)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/bib/check-upgrade")
async def bib_check(pid: str):
    try:
        return await service.check_upgrade(lib(), cfg(), pid)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/bib/accept-published")
async def bib_accept_published(pid: str):
    try:
        return await service.apply_published(lib(), cfg(), pid)
    except Exception as e:
        _err(e)


class DblpIn(BaseModel):
    key: str


@app.post("/api/papers/{pid}/bib/accept-dblp")
async def bib_accept(pid: str, body: DblpIn):
    try:
        return await service.apply_dblp_key(lib(), cfg(), pid, body.key)
    except Exception as e:
        _err(e)


# ---------------- the decision API over a lookup (review.py): one state, used by the BibTeX panel and the library
@app.post("/api/papers/{pid}/bib/review/check")
async def review_check(pid: str):
    try:
        return await review.check(lib(), cfg(), pid)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/bib/review/keep")
def review_keep(pid: str):
    try:
        return review.keep(lib(), pid)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/bib/review/decide")
async def review_decide(pid: str):
    try:
        return await review.let_model_decide(lib(), cfg(), pid)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/bib/review/use")
async def review_use(pid: str, body: DblpIn):
    try:
        return await review.use(lib(), cfg(), pid, body.key)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/bib/review/revert")
async def review_revert(pid: str):
    try:
        return await review.revert(lib(), cfg(), pid)
    except Exception as e:
        _err(e)


@app.get("/api/export.bib")
def export(folder: str | None = None, include_sub: bool = True, ids: str | None = None):
    """The library's, a folder's or (ids=a,b,c) the chosen papers' BibTeX."""
    pids = {i for i in ids.split(",") if i} if ids is not None else None
    txt = service.export_bib(lib(), folder, include_sub, pids)
    name = "snowlit.bib"
    if folder:
        f = next((x for x in lib().folders() if x["id"] == folder), None)
        if f:
            name = "".join(c if c.isalnum() or c in "-_" else "_" for c in f["name"]) + ".bib"
    return PlainTextResponse(txt, media_type="application/x-bibtex",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


class BibImportIn(BaseModel):
    text: str           # the .bib file's content (read by the browser)
    name: str = ""      # its file name, for the report


class BibApplyIn(BaseModel):
    id: str                                   # the preview's id
    choices: dict[str, dict] = {}             # entry index -> {"action": ..., "keep_key": bool}
    keep_keys: bool = True                    # new papers keep the file's citation keys
    folder: str | None = None
    fetch_pdfs: bool = False                  # arXiv PDFs for the new papers (paced; off by default)


@app.post("/api/bib/import/preview")
async def bib_import_preview(body: BibImportIn):
    """What importing a .bib would do, entry by entry (NDJSON progress, then the plan). Writes nothing."""
    L, C = lib(), cfg()
    try:
        L.check_writable()
    except Exception as e:
        _err(e)
    return _ndjson(lambda: service.preview_bib_import(L, C, body.text, body.name))


@app.post("/api/bib/import/apply")
async def bib_import_apply(body: BibApplyIn):
    L, C = lib(), cfg()
    return _ndjson(lambda: service.apply_bib_import(L, C, body.id, body.choices, body.keep_keys, body.folder,
                                                    body.fetch_pdfs))


class TexIn(BaseModel):
    text: str


@app.post("/api/bib/cited-keys")
def bib_cited_keys(body: TexIn):
    """The citation keys a .tex file uses, against the library (missing, or there under another key)."""
    return service.cited_keys_report(lib(), body.text)


@app.post("/api/bib/check-upgrades")
async def check_all_upgrades():
    return {"checked": await service.check_all_upgrades(lib(), cfg())}


# ---------------- annotations ----------------
@app.get("/api/papers/{pid}/annotations")
def get_ann(pid: str):
    return lib().read_blob(pid, "annotations", {"items": []})


@app.put("/api/papers/{pid}/annotations")
async def put_ann(pid: str, request: Request):
    data = await request.json()
    lib().write_blob(pid, "annotations", {"items": data.get("items", [])})
    return {"ok": True}


# ---------------- AI ----------------
@app.get("/api/papers/{pid}/ai")
def ai_cached(pid: str):
    L = lib()
    return {n: L.read_blob(pid, f"ai/{n}") for n in ("summary3", "summary", "highlights", "translation_notes",
                                             "explanations")}


@app.get("/api/papers/{pid}/blocks/{page}")
def page_blocks(pid: str, page: int):
    """The page's paragraphs with their boxes, and their translation if there is one (no AI call)."""
    L = lib()
    try:
        L.get(pid)
        return ai.cached_blocks(L, pid, page, cfg()) or {"page": page, "blocks": ai.page_blocks(L.pdf_path(pid), page)}
    except Exception as e:
        _err(e)


@app.get("/api/papers/{pid}/translation")
def translation_status(pid: str):
    L = lib()
    try:
        L.get(pid)
        return ai.translation_status(L, pid, cfg())
    except Exception as e:
        _err(e)


@app.get("/api/papers/{pid}/translated.pdf")
def translated_pdf(pid: str):
    """The paper with its translated pages set in (built on demand from the cached paragraph translations)."""
    L = lib()
    try:
        L.get(pid)
        result, _meta = ai.translated_pdf(L, cfg(), pid)
        if isinstance(result, bytes):
            return Response(result, media_type="application/pdf", headers={"Cache-Control": "no-cache"})
        return FileResponse(result, media_type="application/pdf", headers={"Cache-Control": "no-cache"})
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/translation/export")
def translation_export(pid: str):
    L = lib()
    try:
        L.get(pid)
        return ai.export_translation(L, pid, cfg())
    except Exception as e:
        _err(e)


@app.delete("/api/papers/{pid}/translation-notes/{nid}")
def translation_note_delete(pid: str, nid: str):
    L = lib()
    try:
        L.get(pid)
        ai.delete_translation_note(L, pid, nid)
        return {"ok": True}
    except Exception as e:
        _err(e)


@app.delete("/api/papers/{pid}/explanations/{eid}")
def explanation_delete(pid: str, eid: str):
    L = lib()
    try:
        L.get(pid)
        ai.delete_explanation(L, pid, eid)
        return {"ok": True}
    except Exception as e:
        _err(e)


# which feature's settings a request kind runs with (body "use" picks another connection and model for it)
_FEATURE_OF = {"summary3": "summary", "summary": "summary", "highlights": "highlights", "explain": "explain",
               "translate": "translate", "translate-note": "translate", "translate-blocks": "translate",
               "equation": "equation"}


@app.post("/api/papers/{pid}/ai/{kind}")
async def ai_run(pid: str, kind: str, request: Request, force: bool = False):
    body = {}
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await request.json()
    L, C = lib(), cfg()
    try:
        if kind in _FEATURE_OF:
            C = ai.with_choice(C, _FEATURE_OF[kind], body.get("use"))
        if kind == "summary3":
            return await ai.summary3(L, C, pid, force)
        if kind == "summary":
            return await ai.summary(L, C, pid, force)
        if kind == "highlights":
            return await ai.highlights(L, C, pid, force)
        if kind == "explain":
            img = base64.b64decode(body["image"]) if body.get("image") else None
            return await ai.explain(L, C, pid, body.get("text", ""), body.get("page"), img, body.get("rect"),
                                    body.get("replace"))
        if kind == "translate":
            return await ai.translate(L, C, pid, body.get("text", ""), body.get("page"))
        if kind == "equation":
            img = base64.b64decode(body.get("image") or "")
            return await ai.equation(L, C, pid, img, int(body.get("page") or 0), body.get("rect"), force)
        if kind == "equation-save":
            return ai.save_equation(L, pid, int(body.get("page") or 0), body.get("rect") or [0, 0, 0, 0],
                                    str(body.get("latex") or ""))
    except Exception as e:
        _err(e)
    raise HTTPException(404, "unknown feature")


class ChatIn(BaseModel):
    message: str
    images: list[str] = []
    quote: str = ""
    page: int | None = None
    use: dict | None = None  # this paper's chosen connection and model; the chat router is not asked then


# ---------------- AI streaming (NDJSON: one JSON event per line) ----------------
def _ndjson(gen_factory):
    async def body():
        try:
            async for ev in gen_factory():
                yield json.dumps(ev, ensure_ascii=False) + "\n"
        except Exception as e:  # report errors in-band; HTTP status is already 200
            msg = str(e) if isinstance(e, (ValueError, ProviderError, KeyError)) else f"{type(e).__name__}: {e}"
            yield json.dumps({"t": "error", "message": msg or tr("server.error")}, ensure_ascii=False) + "\n"
    return StreamingResponse(body(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/papers/{pid}/stream/{kind}")
async def ai_stream(pid: str, kind: str, request: Request, force: bool = False):
    body = {}
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await request.json()
    L, C0 = lib(), cfg()
    try:
        L.get(pid)
    except Exception as e:
        _err(e)

    async def gen():
        C = ai.with_choice(C0, _FEATURE_OF.get(kind, ""), body.get("use")) if kind in _FEATURE_OF else C0
        if kind in ("summary3", "summary"):
            cached = None if force else L.read_blob(pid, f"ai/{kind}")
            if cached:
                yield {"t": "done", "result": cached, "cached": True}
                return
            job = (ai.job_summary3 if kind == "summary3" else ai.job_summary)(L, C, pid)
        elif kind == "explain":
            img = base64.b64decode(body["image"]) if body.get("image") else None
            job = ai.job_explain(L, C, pid, body.get("text", ""), body.get("page"), img, body.get("rect"),
                                 body.get("replace"))
        elif kind == "translate":
            job = ai.job_translate(L, C, pid, body.get("text", ""), body.get("page"))
        elif kind == "translate-note":
            job = ai.job_translate_note(L, C, pid, body.get("text", ""), body.get("page"))
        elif kind == "translate-blocks":
            page = int(body.get("page", 1))
            cached = None if force else ai.cached_blocks(L, pid, page, C)
            if cached:
                yield {"t": "done", "result": cached, "cached": True}
                return
            if not ai.page_blocks(L.pdf_path(pid), page):
                yield {"t": "done", "result": ai.store_empty_page(L, pid, page, C)}
                return
            job = ai.job_translate_blocks(L, C, pid, page)
        else:
            raise ValueError(tr("server.noStreaming", kind=kind))
        async for ev in ai.stream_job(C, job):
            yield ev
    return _ndjson(gen)


@app.post("/api/papers/{pid}/chats/{cid}/stream")
async def chat_stream(pid: str, cid: str, body: ChatIn):
    L, C = lib(), cfg()
    imgs = [base64.b64decode(i) for i in body.images][:4]

    async def gen():
        C2 = ai.with_choice(C, "chat", body.use)
        job = await ai.job_chat(L, C2, pid, cid, body.message, imgs or None, body.quote, body.page, route=not body.use)
        async for ev in ai.stream_job(C2, job):
            yield ev
    return _ndjson(gen)


# ---------------- provider tools (settings screen) ----------------
@app.post("/api/providers/preview")
async def provider_preview(request: Request):
    conf = await request.json()
    try:
        return {"command": preview(conf)}
    except Exception as e:
        _err(e)


@app.post("/api/providers/test")
async def provider_test(request: Request):
    """Send a tiny prompt with the given (possibly unsaved) provider config and time it."""
    conf = await request.json()
    name = conf.get("_name")
    conf = _with_stored_secrets(conf)  # masked secrets -> the stored ones, at their saved address only
    t0 = time.monotonic()
    first = None
    out = []
    report: dict = {}
    done = False
    try:
        # room for a reasoning model to think before it answers (50 tokens could end before any text)
        async for ev in make_provider(conf).stream("Reply with exactly: OK", [Msg("user", "ping")], None, 300):
            if ev.get("t") == "delta":
                if first is None:  # 0.0 is a time too (Windows' clock is coarse)
                    first = time.monotonic() - t0
                out.append(ev["text"])
            elif ev.get("t") == "usage":
                report = ev
        done = True
    except Exception as e:
        return {"ok": False, "error": str(e)[:600], "seconds": round(time.monotonic() - t0, 2)}
    finally:  # a test is a model call too: it goes into the usage log as feature "test", with its real outcome
        usage.record(feature="test", connection=name or "", kind=conf.get("type", ""),
                     model=report.get("model") or conf.get("model"), effort=conf.get("effort"),
                     input=report.get("input"), output=report.get("output"), seconds=time.monotonic() - t0,
                     ok=done and bool("".join(out).strip()))
    reply = "".join(out).strip()
    if not reply:  # an empty answer is a failure, as it is for every feature
        return {"ok": False, "error": tr("ai.empty", provider=name or conf.get("type", "")),
                "seconds": round(time.monotonic() - t0, 2)}
    return {"ok": True, "reply": reply[:200], "seconds": round(time.monotonic() - t0, 2),
            "first_token_seconds": round(first, 2) if first is not None else None}


@app.get("/api/usage")
def usage_totals():
    """Token usage on this machine: this month, last month, all time; by connection+model and by feature."""
    return usage.totals()


@app.post("/api/providers/status")
async def provider_status(request: Request):
    """Readiness of each (possibly unsaved) provider: CLI on PATH, API key present, ChatGPT signed in."""
    body = await request.json()
    out = {}
    for name, conf in (body.get("providers") or {}).items():
        try:
            ok, note = make_provider(conf).ready()
        except Exception as e:
            ok, note = False, str(e)[:80]
        out[name] = {"ready": ok, "note": note}
    return out


def _with_stored_secrets(conf: dict) -> dict:
    """A (possibly unsaved) connection from the settings screen, with masked secrets taken from the saved one,
    but only while it still points at the saved address: a saved key never goes to an address being typed."""
    conf = dict(conf)
    name = conf.pop("_name", None)
    stored = cfg()["providers"].get(name) if name else None
    if not isinstance(stored, dict):
        return conf
    res = {**stored, **{k: v for k, v in conf.items() if not (isinstance(v, str) and v.startswith("••••"))}}
    if not config.same_place(res, stored):
        for k in config.SECRET_KEYS:
            if k in stored and not config.fresh_secret(conf.get(k), stored[k]):
                res[k] = ""
    return res


@app.get("/api/ai/catalog")
def ai_catalog():
    """Connection kinds (effort support, program, install link) and the templates "add connection" offers."""
    return catalog.describe()


@app.post("/api/ai/clis")
async def ai_clis(request: Request):
    """Command-line programs: installed or not, where, signed in. Run when Settings opens or on refresh only."""
    body = await request.json()
    return await catalog.detect(body.get("providers") or {})


@app.post("/api/providers/models")
async def provider_models(request: Request):
    """The model list of a (possibly unsaved) connection, each model with its effort levels."""
    conf = await request.json()
    fresh = bool(conf.pop("_fresh", False))  # "refresh" on the settings screen: ask the provider again
    conf = _with_stored_secrets(conf)
    try:
        return await catalog.list_models(conf, fresh)
    except Exception as e:
        return {"models": [], "source": "none", "error": str(e)[:300]}


# ---------------- Decision APIs (settings screen) ----------------
@app.get("/api/decisions")
def decisions_info():
    """The Decision APIs, where each takes its key from (never the key) and the effective choice per use.
    The choices themselves are saved through /api/settings ("decisions")."""
    return decisions.describe(cfg())


@app.get("/api/decisions/models")
async def decisions_models(api: str):
    """The decision models an API offers now (asks OpenRouter's public model list; on request only)."""
    try:
        return {"models": await decisions.list_models(cfg(), api)}
    except decisions.DecisionError as e:
        raise HTTPException(502, str(e))


# ---------------- ChatGPT sign-in (server-wide, tokens in the secret store) ----------------
class RedirectIn(BaseModel):
    redirect_url: str


class LoginIn(BaseModel):
    new_account: bool = False  # register a different ChatGPT account instead of reusing the saved one
    consent: bool = False      # ask again for ChatGPT plan permission after it was declined


@app.get("/api/auth/chatgpt")
def chatgpt_status():
    return chatgpt.auth().status()


@app.post("/api/auth/chatgpt/login")
async def chatgpt_login(body: LoginIn | None = None):
    body = body or LoginIn()
    try:
        return await chatgpt.auth().start_browser(new_account=body.new_account, consent=body.consent)
    except Exception as e:
        _err(e)


@app.post("/api/auth/chatgpt/complete")
async def chatgpt_complete(body: RedirectIn):
    try:
        return await chatgpt.auth().complete(body.redirect_url)
    except Exception as e:
        _err(e)


@app.get("/api/auth/chatgpt/models")
async def chatgpt_models():
    try:
        return await chatgpt.auth().models()
    except Exception as e:
        _err(e)


@app.post("/api/auth/chatgpt/ack")
async def chatgpt_ack():  # async: same thread as token refreshes, so no lost write
    return chatgpt.auth().acknowledge_welcome()


@app.post("/api/auth/chatgpt/cancel")
async def chatgpt_cancel():
    return await chatgpt.auth().cancel()


@app.post("/api/auth/chatgpt/logout")
async def chatgpt_logout():
    return await chatgpt.auth().logout()


@app.get("/api/papers/{pid}/chats")
def chats(pid: str):
    return ai.list_chats(lib(), pid)


@app.post("/api/papers/{pid}/chats")
def chat_new(pid: str):
    return ai.new_chat(lib(), pid)


@app.delete("/api/papers/{pid}/chats/{cid}")
def chat_del(pid: str, cid: str):
    ai.delete_chat(lib(), pid, cid)
    return {"ok": True}


@app.post("/api/papers/{pid}/chats/{cid}")
async def chat_send(pid: str, cid: str, body: ChatIn):
    try:
        imgs = [base64.b64decode(i) for i in body.images][:4]
        return await ai.chat(lib(), cfg(), pid, cid, body.message, imgs or None, body.quote, body.page)
    except Exception as e:
        _err(e)


@app.get("/api/papers/{pid}/references")
def paper_references(pid: str):
    try:
        return service.references(lib(), pid)
    except Exception as e:
        _err(e)


@app.get("/api/papers/{pid}/text")
def paper_text(pid: str, pages: str = "", max_chars: int = 30000):
    """Extracted text by page ("3", "2-5"; empty = from page 1), capped at max_chars (for agents and tools)."""
    try:
        lib().get(pid)
        pg = ai.pages(lib(), pid)
    except Exception as e:
        _err(e)
    total = len(pg)
    lo, _, hi = (pages or "1").partition("-")
    try:
        first = max(1, int(lo))
        last = min(total, int(hi) if hi else (first if pages else total))
    except ValueError:
        raise HTTPException(400, "pages: use N or N-M")
    out, used, truncated = [], 0, False
    for n in range(first, last + 1):
        text = pg[n - 1]
        if used + len(text) > max(1000, max_chars):
            text, truncated = text[:max(0, max(1000, max_chars) - used)], True
        out.append({"page": n, "text": text})
        used += len(text)
        if truncated:
            break
    return {"total_pages": total, "pages": out, "truncated": truncated}


@app.get("/api/papers/{pid}/equations")
def paper_equations(pid: str):
    try:
        return service.equations(lib(), pid)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/references/{i}/lookup")
async def reference_lookup(pid: str, i: int):
    try:
        return await service.lookup_reference(lib(), cfg(), pid, i)
    except Exception as e:
        _err(e)


@app.post("/api/papers/{pid}/references/{i}/add")
async def reference_add(pid: str, i: int):
    try:
        return await service.add_reference(lib(), cfg(), pid, i)
    except Exception as e:
        _err(e)


@app.get("/api/papers/{pid}/bib.txt")
def bib_txt(pid: str, preset: str | None = None):
    """The entry as text; `preset` renders it as Compact/Standard/Extended/Custom without saving."""
    try:
        meta = lib().get(pid)
    except Exception as e:
        _err(e)
    return PlainTextResponse(service.render_entry(cfg(), meta, preset) if preset else meta.get("bib", {}).get("raw", ""))


@app.get("/api/bib/validate")
def validate(raw: str):
    e = parse_entry(raw)
    return {"ok": bool(e), "type": e.type if e else None, "key": e.key if e else None}


# ---------------- static UI ----------------
class WebAssets(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        # A Windows registry entry can override .mjs. Module workers require a JavaScript MIME type.
        if path.endswith(".mjs") and response.status_code == 200:
            response.headers["content-type"] = "text/javascript"
        return response


if (WEB_DIR / "index.html").exists():
    app.mount("/assets", WebAssets(directory=WEB_DIR / "assets"), name="assets")

    @app.get("/{rest:path}")
    def spa(rest: str):
        f = WEB_DIR / rest
        if rest and f.is_file() and WEB_DIR in f.resolve().parents:
            return FileResponse(f)
        # always revalidated: after an update the page must load the new asset names (the assets themselves are
        # content-hashed and may be cached)
        return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})
else:
    @app.get("/")
    def no_ui():
        return Response("Snowlit API is running. Build the web UI (see README).", media_type="text/plain")


def main():
    import argparse
    import sys
    if sys.argv[1:2] == ["mcp"]:  # `snowlit mcp`: MCP server for AI agents (stdio), talks to a running Snowlit
        from .mcp_server import main as mcp_main
        return mcp_main(sys.argv[2:])

    import uvicorn
    ap = argparse.ArgumentParser(prog="snowlit", description="Snowlit paper reader (`snowlit mcp` for the MCP server)")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--library", help="library folder (e.g. inside Google Drive)")
    ap.add_argument("--token", help="require this token (use when exposing the server)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser")
    a = ap.parse_args()
    _state["overrides"] = {"library": a.library, "token": a.token}
    _state.pop("cfg", None)
    c = cfg()
    host = a.host or c["server"]["host"]
    if host not in ("127.0.0.1", "localhost") and not c["server"].get("token"):
        raise SystemExit(tr("server.hostNeedsToken"))
    port = a.port or c["server"]["port"]
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}"
    local = host in ("127.0.0.1", "localhost")
    running = _running(f"http://127.0.0.1:{port}") if local else None
    if running is not None:  # already up (or the port is taken): open it instead of failing to bind
        if not running:
            raise SystemExit(tr("server.portBusy", port=port))
        print(tr("server.alreadyRunning", url=url))
        if not a.no_browser:
            import webbrowser
            webbrowser.open(url)
        return
    print(f"Snowlit: {url}  library={Path(c['library_dir']).expanduser()}")
    if local and not a.no_browser:
        import threading
        import webbrowser
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")


def _running(base: str) -> bool | None:
    """None: nothing listens there. True: a Snowlit server answers. False: something else holds the port."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(base)
    with socket.socket() as sock:
        sock.settimeout(0.5)
        if sock.connect_ex((u.hostname, u.port)) != 0:
            return None
    try:
        import httpx
        r = httpx.get(base + "/api/health", timeout=2)
        return r.status_code == 401 or (r.status_code == 200 and r.json().get("ok") is True)
    except Exception:
        return False


if __name__ == "__main__":
    main()

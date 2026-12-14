"""Import papers and manage their BibTeX.

BibTeX is rendered by code (bib/render.py) from a structured record taken from
dblp / Crossref / arXiv; the record and where it came from are stored next to
the rendered text. A manually pasted entry is stored as pasted.
"""
from __future__ import annotations

import re
import time
import unicodedata

import httpx

from .ai import jev
from .bib import bib_store
from .bib.bib_store import (apply_paste, apply_resolved, bib_style, rename_key, render_entry_full,  # noqa: F401
                            rerender, rerender_all, set_identifiers, unique_key, validate_entry, UserPaste,
                            UserEdit, apply_edit, keep_version)
from .bib.bibtex import make_key, norm_title, parse_entry, set_key
from .bib.dblp import SourceUnavailable
from .bib.render import render, render_full
from .bib.resolver import UA, Resolved, Resolver, find_arxiv_id, find_doi, title_match
from .pdftext import first_page_text, sniff
from .netfetch import fetch_pdf
from .storage import Library, LibraryReadOnly
from . import i18n
from .i18n import t as tr


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": UA})


def make_resolver(cfg: dict, client: httpx.AsyncClient) -> Resolver:
    verify = None
    j = cfg.get("jev", {})
    if j.get("enabled") and j.get("verify_bib"):
        async def verify(ours, hit):
            return await jev.same_paper(cfg, ours, hit)
    return Resolver(client, verify=verify, verify_threshold=float(j.get("accept_threshold", 0.9)))


_DIFF_FIELDS = ("year", "pages", "volume", "number")


async def _crossref_diff(res: Resolved, client=None) -> list[dict] | None:
    """Roadmap 8: for an entry from dblp with a DOI, what Crossref (the DOI's registration) says differently
    about year / pages / volume / number. Shown to the user; never written into the entry (code, not AI).
    Venue names are left out: the two always word them differently. None when Crossref couldn't be asked."""
    rec = res.record
    if res.status != "dblp" or not rec.get("doi") or rec["doi"].lower().startswith("10.48550/"):
        return []  # arXiv's DOIs are registered with DataCite, not Crossref: nothing to compare
    own = client is None
    c = client or _client()
    try:
        other = await Resolver(c).crossref_record(rec["doi"])
    except LookupError:  # the DOI isn't in Crossref: nothing to compare
        return []
    except SourceUnavailable:
        return None
    finally:
        if own:
            await c.aclose()
    norm = lambda f, v: re.sub(r"\s*[-–—]+\s*", "-", str(v or "")).strip().lower() if f == "pages" else str(v or "").strip().lower()
    return [{"field": f, "dblp": rec.get(f, ""), "crossref": other.get(f, "")} for f in _DIFF_FIELDS
            if rec.get(f) and other.get(f) and norm(f, rec[f]) != norm(f, other[f])]


def _trust(status: str, preprint: bool) -> int:
    """How much a source's record is trusted (higher wins)."""
    if status == "dblp":
        return 1 if preprint else 3
    return {"doi": 2, "arxiv": 1}.get(status, 0)


STYLE_KEYS = ("bib_preset", "bib_fields", "bib_unicode", "protect_title", "bib_venue", "bib_authors", "bib_arxiv")


def render_entry(cfg: dict, meta: dict, preset: str | None = None) -> str:
    return render_entry_full(cfg, meta, preset)[0]


async def resolve_bib(lib: Library, cfg: dict, pid: str, client: httpx.AsyncClient | None = None) -> dict:
    pending = lib.pending(pid)
    meta = lib.get(pid)
    own = client is None
    client = client or _client()
    try:
        r = make_resolver(cfg, client)
        res: Resolved | None = await r.resolve(title=meta.get("title", ""), doi=meta.get("doi", ""),
                                               arxiv_id=meta.get("arxiv_id", ""), authors=meta.get("authors"),
                                               year=meta.get("year", ""))
        diff = await _crossref_diff(res, client) if res else None
    finally:
        if own:
            await client.aclose()
    with pending:
        meta = lib.get(pid)
        old = meta.get("bib") or {}
        if res and old.get("raw") and old.get("status") != "manual" and r.notes and \
                _trust(res.status, res.is_preprint) < _trust(old.get("status", ""), old.get("is_preprint", False)):
            # a better source was unreachable: don't replace a published entry with a preprint
            old.update({"checked_at": time.time(), "lookup_error": i18n.stored(tr("bib.keptExisting", notes=r.notes))})
            meta["bib"] = old
            return lib.save_meta(meta)
        if res:
            try:
                apply_resolved(lib, cfg, meta, res, r.notes)
                meta["bib"]["source_diff"] = diff
            except ValueError as e:  # incomplete record (e.g. no authors): keep what we had, say why
                old.update({"checked_at": time.time(), "lookup_error": i18n.stored(tr("bib.incomplete", error=e))})
                meta["bib"] = old
                return lib.save_meta(meta)
            if r.candidate and res.is_preprint:
                meta["bib"]["candidate"] = r.candidate
        else:
            meta.setdefault("bib", {})
            meta["bib"].update({"checked_at": time.time(), "candidate": r.candidate,
                                "lookup_error": i18n.stored(r.notes or tr("bib.notFound"))})
            meta["bib"].setdefault("status", "unresolved")
        return lib.save_meta(meta)


async def check_upgrade(lib: Library, cfg: dict, pid: str, client=None) -> dict:
    pending = lib.pending(pid)
    meta = lib.get(pid)
    if not meta.get("bib", {}).get("is_preprint"):
        return meta
    own = client is None
    client = client or _client()
    try:
        hit = await make_resolver(cfg, client).find_published(meta.get("title", ""))
        update = {"upgrade": hit, "upgrade_error": None}
    except SourceUnavailable as e:  # "couldn't ask" is not "no published version"
        update = {"upgrade_error": i18n.stored(e)}
    finally:
        if own:
            await client.aclose()
    with pending:
        meta = lib.get(pid)
        if meta["bib"].get("is_preprint"):
            meta["bib"].update(update, upgrade_checked_at=time.time())
            lib.save_meta(meta)
        return meta


async def apply_dblp_key(lib: Library, cfg: dict, pid: str, dblp_key: str, client=None) -> dict:
    """Accept a DBLP record (an upgrade or a reviewed candidate)."""
    pending = lib.pending(pid)
    lib.get(pid)
    own = client is None
    client = client or _client()
    try:
        res = await Resolver(client)._dblp_resolved(dblp_key, dblp_key.startswith("journals/corr/"))
    finally:
        if own:
            await client.aclose()
    with pending:
        meta = lib.get(pid)
        old = meta.get("bib") or {}
        old_alts = [a for a in old.get("alternates") or [] if a.get("key") != dblp_key]
        prev = old.get("record") or {}
        if prev.get("dblp_key") and prev["dblp_key"] != dblp_key and not prev["dblp_key"].startswith("journals/corr/"):
            old_alts.insert(0, {"key": prev["dblp_key"], "title": prev.get("title", ""), "year": prev.get("year", ""),
                                "venue": prev.get("venue_short", ""), "type": prev.get("type", "")})
        apply_resolved(lib, cfg, meta, res)
        meta["bib"]["alternates"] = old_alts
        return lib.save_meta(meta)


# ---------------- import ----------------
async def import_query(lib: Library, cfg: dict, query: str, folder: str | None = None, client=None) -> dict:
    """Import from an arXiv id/URL, a DOI, or a direct PDF URL."""
    q = query.strip()
    own = client is None
    client = client or _client()
    try:
        arx = find_arxiv_id(q) if ("arxiv" in q.lower() or re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", q)) else None
        doi = None if arx else find_doi(q)
        r = Resolver(client)
        if arx:
            dup = lib.find_duplicate(arxiv_id=arx)
            if dup:
                return _file_into(lib, dup, folder) | {"duplicate": True}
            m = await r.arxiv_meta(arx)
            pdf = (await client.get(f"https://arxiv.org/pdf/{arx}")).content
            meta = lib.create_paper({"title": m["title"], "authors": m["authors"], "year": m["year"],
                                     "abstract": m["abstract"], "arxiv_id": arx, "doi": m.get("doi", ""),
                                     "url": f"https://arxiv.org/abs/{arx}",
                                     "folders": [folder] if folder else []}, pdf if pdf[:4] == b"%PDF" else None)
        elif doi:
            dup = lib.find_duplicate(doi=doi)
            if dup:
                return _file_into(lib, dup, folder) | {"duplicate": True}
            meta = lib.create_paper({"doi": doi, "url": f"https://doi.org/{doi}",
                                     "folders": [folder] if folder else []}, None)
        elif q.startswith("http"):
            final_url, pdf = await fetch_pdf(client, q)  # public addresses only, size-capped, must be a PDF
            return await import_pdf(lib, cfg, pdf, folder, url=final_url, client=client)
        else:
            raise ValueError(tr("import.badQuery"))
        meta = await resolve_bib(lib, cfg, meta["id"], client)
        meta = _merge_same_work(lib, meta, folder) or meta
        if arx and (meta.get("bib") or {}).get("record") and not meta["bib"].get("is_preprint"):
            # published: the arXiv record fetched above stays next to it (roadmap 7), no extra request
            pending = lib.pending(meta["id"])
            arec = await r.arxiv_record(arx, m)
            duplicate = meta.get("duplicate")
            with pending:
                meta = lib.get(meta["id"])
                keep_version(lib, meta, Resolved(arec, "arxiv", f"https://arxiv.org/abs/{arx}", True))
                rerender(lib, cfg, lib.get(meta["id"]))  # the arXiv option, if on, now has the arXiv category
                meta = lib.get(meta["id"])
                if duplicate:
                    meta["duplicate"] = True
        return meta
    finally:
        if own:
            await client.aclose()


async def import_pdf(lib: Library, cfg: dict, pdf: bytes, folder: str | None = None, url: str = "",
                     client=None) -> dict:
    if pdf[:4] != b"%PDF":
        raise ValueError(tr("import.notPdf"))
    meta = lib.create_paper({"url": url, "folders": [folder] if folder else []}, pdf)
    pending = lib.pending(meta["id"])
    s = sniff(lib.pdf_path(meta["id"]))
    if s.get("doi"):  # before anything uses it: a DOI on page 1 may belong to a cited or related work
        s["doi"] = await _own_doi(s["doi"], s.get("title", ""), first_page_text(lib.pdf_path(meta["id"])), client)
    dup = lib.find_duplicate(arxiv_id=s["arxiv_id"], doi=s["doi"], norm=norm_title(s["title"]))
    if dup and dup["id"] != meta["id"]:
        with pending:
            lib.delete_paper(meta["id"], permanent=True)  # the copy we just made, not the user's paper
        with lib.locked(dup["id"]):
            if not lib.get(dup["id"]).get("has_pdf"):
                lib.attach_pdf(dup["id"], pdf)
            return _file_into(lib, dup, folder) | {"duplicate": True}
    with pending:
        meta = lib.get(meta["id"])
        meta.update({k: v for k, v in s.items() if v and k not in ("arxiv_id", "doi")})
        lib.save_meta(meta)
        if s.get("arxiv_id") or s.get("doi"):  # identifiers found by code in the PDF
            set_identifiers(lib, meta, arxiv_id=s.get("arxiv_id") or None, doi=s.get("doi") or None)
    try:
        meta = await resolve_bib(lib, cfg, meta["id"], client)
    except (KeyError, LibraryReadOnly):
        raise
    except Exception:
        return lib.get(meta["id"])
    return _merge_same_work(lib, meta, folder) or meta


async def _own_doi(doi: str, title: str, page1: str, client=None) -> str:
    """The DOI found on page 1, kept only if its record's title is this paper's: printed on page 1, or close to
    the title read from the PDF. A DOI that can't be checked (source down) or doesn't exist is not used; the
    paper is then looked up by its title."""
    own = client is None
    c = client or _client()
    try:
        rec = await Resolver(c).crossref_record(doi)
    except (SourceUnavailable, LookupError):
        return ""
    finally:
        if own:
            await c.aclose()
    squash = lambda s: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", s or "").lower())
    t = squash(rec.get("title"))
    if len(t) >= 12 and (t[:80] in squash(page1) or (title and title_match(title, rec.get("title", "")) >= 0.9)):
        return doi
    return ""


def _same_work(a: dict, b: dict) -> bool:
    """Same published record: the resolved DOI or dblp record agree (code, identifiers only)."""
    ba, bb = a.get("bib") or {}, b.get("bib") or {}
    dois = lambda m, bib: {d.lower() for d in (m.get("doi"), (bib.get("record") or {}).get("doi")) if d}
    if dois(a, ba) & dois(b, bb):
        return True
    src = ba.get("source_url") or ""
    return ba.get("status") == "dblp" and not ba.get("is_preprint") and src == bb.get("source_url")


def _merge_same_work(lib: Library, meta: dict, folder: str | None) -> dict | None:
    """A new import that resolved to a paper already in the library (e.g. its arXiv id after its DOI):
    keep the existing paper, give it what the new copy brought (arXiv id, PDF), and drop the new copy."""
    if (meta.get("bib") or {}).get("status") not in ("dblp", "doi"):
        return None
    dup = next((p for p in lib.papers() if p["id"] != meta["id"] and _same_work(p, meta)), None)
    if not dup:
        return None
    first, second = sorted((meta["id"], dup["id"]))
    with lib.locked(first), lib.locked(second):
        meta, dup = lib.get(meta["id"]), lib.get(dup["id"])
        if not _same_work(meta, dup):
            return None
        if meta.get("arxiv_id") and not dup.get("arxiv_id"):
            dup = set_identifiers(lib, dup, arxiv_id=meta["arxiv_id"])
        if meta.get("has_pdf") and not dup.get("has_pdf"):
            lib.attach_pdf(dup["id"], lib.pdf_path(meta["id"]).read_bytes())
        lib.delete_paper(meta["id"], permanent=True)  # the copy this import just made, not the user's paper
        return _file_into(lib, lib.get(dup["id"]), folder) | {"duplicate": True}


def _file_into(lib: Library, meta: dict, folder: str | None) -> dict:
    with lib.locked(meta["id"]):
        meta = lib.get(meta["id"])
        if folder and folder not in meta.get("folders", []):
            meta["folders"] = meta.get("folders", []) + [folder]
            lib.save_meta(meta)
        return meta


def export_bib(lib: Library, folder: str | None = None, include_sub: bool = True) -> str:
    ids = lib.descendants(folder) if (folder and include_sub) else ({folder} if folder else None)
    entries = []
    for p in lib.papers():
        raw = p.get("bib", {}).get("raw")
        if not raw:
            continue
        if ids is not None and not (set(p.get("folders", [])) & ids):
            continue
        entries.append((p["bib"].get("key", ""), raw.strip()))
    entries.sort()
    return "\n\n".join(r for _, r in entries) + ("\n" if entries else "")


# ---------------- the open paper's reference list (citation cards) ----------------
def references(lib: Library, pid: str) -> dict:
    """Entries of the paper's bibliography, read from its PDF once and cached."""
    from . import references as refs
    with lib.locked(pid):
        cached = lib.read_blob(pid, "references")
        if cached and cached.get("version") == refs.VERSION:
            return cached
        path = lib.pdf_path(pid)
        data = refs.extract(path) if path.exists() else {"version": refs.VERSION, "entries": []}
        if lib.can_cache(pid):
            lib.write_blob(pid, "references", data)
        return data


def equations(lib: Library, pid: str) -> dict:
    """Where the display equations are (for the reader's fx buttons), found from the PDF's fonts once and cached."""
    from . import equations as eq
    with lib.locked(pid):
        cached = lib.read_blob(pid, "equations")
        if cached and cached.get("version") == eq.VERSION:
            return cached
        path = lib.pdf_path(pid)
        data = eq.detect(path) if path.exists() else {"version": eq.VERSION, "pages": {}}
        if lib.can_cache(pid):
            lib.write_blob(pid, "equations", data)
        return data


def _in_library(lib: Library, record: dict | None, ids: dict, title: str | None) -> str | None:
    rec = record or {}
    dup = lib.find_duplicate(arxiv_id=rec.get("eprint") or ids.get("arxiv") or "", doi=rec.get("doi") or ids.get("doi") or "",
                             norm=norm_title(rec.get("title") or title or ""))
    return dup["id"] if dup else None


async def lookup_reference(lib: Library, cfg: dict, pid: str, i: int, client=None) -> dict:
    """Identify one bibliography entry with the same deterministic resolver as the library."""
    return (await _lookup_reference(lib, cfg, pid, i, client))[0]


async def _lookup_reference(lib: Library, cfg: dict, pid: str, i: int, client=None) -> tuple[dict, Resolved | None]:
    from . import references as refs
    entries = references(lib, pid)["entries"]
    if not 0 <= i < len(entries):
        raise KeyError(i)
    entry = entries[i]
    text = entry["text"]
    ids, title, authors = refs.identifiers(text), refs.title_guess(text), refs.authors_guess(text)
    own = client is None
    client = client or _client()
    try:
        r = make_resolver(cfg, client)
        res = await r.resolve(title=title or "", doi=ids["doi"] or "", arxiv_id=ids["arxiv"] or "", authors=authors)
    finally:
        if own:
            await client.aclose()
    out = {"i": i, "entry": entry, "title_guess": title, "ids": ids, "notes": r.notes,
           "candidate": r.candidate, "found": bool(res)}
    if res:
        raw, warn = render_full(res.record, "snowlit", **bib_style(cfg))
        rec = res.record
        out.update({"record": rec, "status": res.status, "is_preprint": res.is_preprint, "source_url": res.source_url,
                    "bibtex": set_key(raw, make_key(parse_entry(render(rec, "x", "extended", unicode="utf8")),
                                                     cfg.get("citekey_pattern") or "{auth}{year}{title}")),
                    "render_warnings": warn})
    out["in_library"] = _in_library(lib, res.record if res else None, ids, title)
    return out, res


async def add_reference(lib: Library, cfg: dict, pid: str, i: int, client=None) -> dict:
    """Put a cited work into the library, filed with the citing paper. arXiv/DOI entries come with
    their PDF through the normal import; otherwise the resolved record is stored without a PDF."""
    look, res = await _lookup_reference(lib, cfg, pid, i, client)
    if look["in_library"]:
        return lib.get(look["in_library"]) | {"duplicate": True}
    folders = lib.get(pid).get("folders") or []
    rec = look.get("record") or {}
    arxiv = rec.get("eprint") or look["ids"].get("arxiv")
    doi = rec.get("doi") or look["ids"].get("doi")
    if arxiv or doi:
        meta = await import_query(lib, cfg, arxiv or doi, folders[0] if folders else None, client)
        if len(folders) > 1:
            with lib.locked(meta["id"]):
                duplicate = meta.get("duplicate")
                meta = lib.get(meta["id"])
                meta["folders"] = sorted(set(meta.get("folders") or []) | set(folders))
                lib.save_meta(meta)
                if duplicate:
                    meta["duplicate"] = True
        return meta
    if not look["found"]:
        raise ValueError(tr("refs.notVerified"))
    meta = lib.create_paper({"title": rec.get("title", ""), "authors": rec.get("authors", []), "year": rec.get("year", ""),
                             "folders": folders}, None)
    with lib.locked(meta["id"]):
        meta = lib.get(meta["id"])
        apply_resolved(lib, cfg, meta, res)
        return lib.save_meta(meta)

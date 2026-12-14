"""Import papers and manage their BibTeX.

BibTeX is rendered by code (bib/render.py) from a structured record taken from
dblp / Crossref / arXiv; the record and where it came from are stored next to
the rendered text. A manually pasted entry is stored as pasted.
"""
from __future__ import annotations

import re
import time
import unicodedata

from dataclasses import replace

import httpx

from .ai import decisions
from . import review
from .bib import bib_store, pacing
from .bib.bib_store import (apply_paste, apply_resolved, bib_style, rename_key, render_entry_full,  # noqa: F401
                            rerender, rerender_all, set_identifiers, unique_key, validate_entry, UserPaste,
                            UserEdit, apply_edit, keep_version)
from .bib.bibtex import make_key, norm_title, parse_entry, set_key, strip_latex
from .bib.dblp import Dblp, SourceUnavailable
from .bib.render import render, render_full
from .bib.resolver import UA, Resolved, Resolver, find_arxiv_id, find_doi, title_match, title_match_conflict  # noqa: F401
from .pdftext import first_page_text, sniff
from .netfetch import fetch_pdf
from .storage import Library, LibraryReadOnly
from . import i18n
from .i18n import t as tr


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": UA})


def make_resolver(cfg: dict, client: httpx.AsyncClient) -> Resolver:
    """With a Decision API chosen for verification, the resolver may ask it about a grey-zone dblp hit ("same
    work") and about a published-version candidate code already found ("is the published version of"). Accept/veto
    only: the resolver's code checks still decide, and only the API, model and probability are kept (jev_p,
    verified_by, and the published-version evidence)."""
    try:
        u = decisions.use(cfg, "verify")
    except decisions.DecisionError:
        u = None  # unknown API in the settings: no verifier, every grey-zone match goes to the user
    if u is None:
        return Resolver(client)

    async def with_authors(hit):
        cand = dict(hit)
        if not cand.get("authors") and cand.get("key"):  # dblp search hits carry no authors: fetch them
            try:
                cand["authors"] = (await Dblp(client).authors_of([cand["key"]])).get(cand["key"]) or []
            except (SourceUnavailable, ValueError):
                pass
        return cand

    async def verify(ours, hit):
        return await decisions.same_paper(u, ours, await with_authors(hit), client)

    async def verify_published(ours, candidate):
        return await decisions.published_version(u, ours, await with_authors(candidate), client)
    return Resolver(client, verify=verify, verify_threshold=u.threshold, verify_name=u.label,
                    verify_published=verify_published)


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


async def resolve_bib(lib: Library, cfg: dict, pid: str, client: httpx.AsyncClient | None = None, *,
                      fresh: bool = False) -> dict:
    """Look the paper up again. A record the user chose (bib_store.pinned) is kept, like the citation key: what the
    lookup found is only offered in the review list. `fresh` ("Look up again from scratch") drops that choice and
    the earlier review, and takes what code finds now."""
    pending = lib.pending(pid)
    meta = lib.get(pid)
    lib.check_writable()  # the result is kept with the paper: ask no source (nor a paid decision model) if it can't be
    asked = review.answered_for(meta)
    pin = not fresh and bib_store.pinned(meta.get("bib") or {})
    prior = None if fresh else (meta.get("bib") or {}).get("review")
    review_state = None
    own = client is None
    client = client or _client()
    try:
        r = make_resolver(cfg, client)
        title, title_from, arx = await paper_title(meta, r, lib=lib)
        res: Resolved | None = await r.resolve(title=title, doi=paper_doi(lib, meta),
                                               arxiv_id=meta.get("arxiv_id", ""), authors=meta.get("authors"),
                                               year=meta.get("year", ""), arxiv=arx, title_from=title_from)
        # with a Decision API set for verification: "same paper?" / "which one?" over what code found (review.py)
        if not pin:
            res, review_state = await review.decide(cfg, r, res, client, prior)
        diff = await _crossref_diff(res, client) if res and not pin else None
    finally:
        if own:
            await client.aclose()
    with pending:  # the paper as it is now (a key renamed meanwhile stays); gone or its PDF replaced: dropped
        meta = lib.get(pid)
        if review.answered_for(meta) != asked:
            return meta  # its identifiers, entry or review (the user's choice) changed while the sources answered
        if pin:
            return lib.save_meta(_keep_choice(lib, cfg, meta, r, res, prior))
        meta = _resolved_into(lib, cfg, meta, r, res, diff)
        review.store(meta, review.reconcile(review_state, prior, meta, res))
        if review_state and review_state.get("state") == "choose" and not res and not r.notes:
            meta["bib"]["lookup_error"] = None  # nothing was taken because there is a list to pick from, not "not found"
        return lib.save_meta(meta)


def _keep_choice(lib: Library, cfg: dict, meta: dict, r: Resolver, res: Resolved | None, prior: dict | None) -> dict:
    """A lookup over a record the user chose: the record stays. The same record is refreshed from its source (the
    choice kept with it); another one is offered in the review list (review.offer_newer), never written."""
    b = meta["bib"]
    if res is not None and review.same_record(b, res) and \
            _trust(res.status, res.is_preprint) >= _trust(b.get("status", ""), b.get("is_preprint", False)):
        # the same record again, from a source trusted at least as much: refreshed (never a downgrade)
        meta = apply_resolved(lib, cfg, meta, replace(res, match=b.get("match")), r.notes)
    else:
        b.update({"checked_at": time.time(), "lookup_error": i18n.stored(r.notes) if r.notes else None})
    review.store(meta, review.offer_newer(prior, meta, r, res))
    return meta


def _resolved_into(lib: Library, cfg: dict, meta: dict, r: Resolver, res: Resolved | None, diff) -> dict:
    old = meta.get("bib") or {}
    if res and old.get("raw") and old.get("status") != "manual" and r.notes and \
            _trust(res.status, res.is_preprint) < _trust(old.get("status", ""), old.get("is_preprint", False)):
        # a better source was unreachable: don't replace a published entry with a preprint
        old.update({"checked_at": time.time(), "lookup_error": i18n.stored(tr("bib.keptExisting", notes=r.notes))})
        meta["bib"] = old
        return meta
    if res and res.is_preprint and old.get("raw") and old.get("status") in ("dblp", "doi") and \
            not old.get("is_preprint"):
        # an entry that is already a published record is never replaced by a preprint on a re-resolve (the
        # published record may have been the user's choice, or found by a source that answered differently now)
        old.update({"checked_at": time.time(), "lookup_error": i18n.stored(tr("bib.keptPublished")),
                    "candidate": r.candidate})
        meta["bib"] = old
        return meta
    if res:
        try:
            apply_resolved(lib, cfg, meta, res, r.notes)
            meta["bib"]["source_diff"] = diff
        except ValueError as e:  # incomplete record (e.g. no authors): keep what we had, say why
            old.update({"checked_at": time.time(), "lookup_error": i18n.stored(tr("bib.incomplete", error=e))})
            meta["bib"] = old
            return meta
        if r.candidate and res.is_preprint:
            meta["bib"]["candidate"] = r.candidate
    else:
        meta.setdefault("bib", {})
        meta["bib"].update({"checked_at": time.time(), "candidate": r.candidate,
                            "lookup_error": i18n.stored(r.notes or tr("bib.notFound"))})
        meta["bib"].setdefault("status", "unresolved")
    return meta


async def check_upgrade(lib: Library, cfg: dict, pid: str, client=None, *, arxiv: dict | None = None,
                        arxiv_error=None, asked: dict | None = None) -> dict:
    """Roadmap 5: ask dblp, arXiv and Crossref whether this preprint has a published version, and keep the
    answer with which source said what and when (bib.json `published`). The entry itself is not changed.
    `arxiv` / `arxiv_error`: arXiv's answer fetched beforehand (check all) for the identifiers in `asked`."""
    pending = lib.pending(pid)
    meta = lib.get(pid)
    if asked is not None and bib_store.paper_identity(meta) != asked:
        arxiv = arxiv_error = None  # fetched for the paper's earlier identifiers: arXiv is asked again
    if not meta.get("bib", {}).get("is_preprint"):
        return meta
    lib.check_writable()  # the answer is kept in bib.json: don't ask anyone if it can't be
    own = client is None
    client = client or _client()
    try:
        r = make_resolver(cfg, client)
        title, _, arx = await paper_title(meta, r, arxiv, arxiv_error)
        check = await r.published_version(
            title=title, arxiv_id=preprint_arxiv_id(meta), doi=paper_doi(lib, meta),
            authors=meta.get("authors"), arxiv=arx if arx is not None else arxiv, arxiv_error=arxiv_error)
    finally:
        if own:
            await client.aclose()
    with pending:  # only the answer goes in, onto the paper as it is now (a key renamed meanwhile stays)
        now = lib.get(pid)
        if bib_store.paper_identity(now) != bib_store.paper_identity(meta):
            return now  # its identifiers changed while the sources answered: the answer is for another paper
        now = bib_store.record_published(lib, now, check)
        for k in bib_store.LEGACY_UPGRADE:  # 0.2's dblp-only state (a paper restored from the trash may have it)
            now["bib"].pop(k, None)
        return lib.save_meta(now)


async def check_all_upgrades(lib: Library, cfg: dict, client=None) -> int:
    """Check every preprint, one after another (never in parallel). arXiv is asked once for all of them (ids in
    batches); dblp and Crossref per paper, paced (bib/pacing.py)."""
    papers = [p for p in lib.papers() if (p.get("bib") or {}).get("is_preprint")]
    if not papers:
        return 0
    lib.check_writable()
    own = client is None
    client = client or _client()
    try:
        metas, err = {}, None
        asked = {p["id"]: bib_store.paper_identity(p) for p in papers}  # what the batch below is fetched for
        ids = [i for i in map(preprint_arxiv_id, papers) if i]
        if ids:
            try:
                metas = await make_resolver(cfg, client).arxiv_meta_many(ids)
            except SourceUnavailable as e:
                err = e.args[0] if e.args else str(e)
        n = 0
        for p in papers:
            try:
                arx_id = preprint_arxiv_id(p)
                await check_upgrade(lib, cfg, p["id"], client, arxiv_error=err if arx_id else None,
                                    arxiv=metas.get(arx_id, {}) if arx_id and err is None else None,
                                    asked=asked[p["id"]])
                n += 1
            except LibraryReadOnly:
                raise
            except Exception:  # one paper's failure (or its removal meanwhile) doesn't stop the others
                pass
        return n
    finally:
        if own:
            await client.aclose()


async def apply_published(lib: Library, cfg: dict, pid: str, client=None) -> dict:
    """Switch to the published version the last check found (its dblp record, or the DOI's Crossref record).
    Takes nothing from the caller: the target is the one stored in bib.json, and its record is fetched again."""
    meta = lib.get(pid)
    pub = (meta.get("bib") or {}).get("published") or {}
    if pub.get("of") is not None and pub["of"] != bib_store.paper_identity(meta):
        raise ValueError(tr("bib.publishedStale"))  # checked for other identifiers: check again first
    target = pub.get("target") or {}
    if target.get("dblp_key"):
        return await apply_dblp_key(lib, cfg, pid, target["dblp_key"], client, found_by="published_check",
                                    target=target)
    if not target.get("doi"):
        raise ValueError(tr("bib.noPublishedTarget"))
    pending = lib.pending(pid)
    own = client is None
    client = client or _client()
    try:
        rec = await Resolver(client).crossref_record(target["doi"])
    finally:
        if own:
            await client.aclose()
    with pending:
        meta = lib.get(pid)
        _same_target(meta, target)
        apply_resolved(lib, cfg, meta, Resolved(rec, "doi", f"https://doi.org/{target['doi']}",
                                                match={"found_by": "published_check", "at": time.time()}))
        return lib.save_meta(meta)


def _same_target(meta: dict, target: dict) -> None:
    """The published version being switched to is still the one stored for this paper (a recheck or an identifier
    change while its record was fetched makes the click stale)."""
    pub = (meta.get("bib") or {}).get("published") or {}
    if (pub.get("target") or {}) != target or \
            (pub.get("of") is not None and pub["of"] != bib_store.paper_identity(meta)):
        raise ValueError(tr("bib.publishedStale"))


async def apply_dblp_key(lib: Library, cfg: dict, pid: str, dblp_key: str, client=None, *,
                         found_by: str = "user", target: dict | None = None, check=None, after=None) -> dict:
    """Accept a DBLP record (an upgrade or a reviewed candidate): the user's choice, said so in bib.json `match`.
    `check(meta)` and `after(meta)` run on the paper as it is when the record arrives, under its lock: the first may
    refuse (raise) to drop the record, the second adds to what is saved."""
    pending = lib.pending(pid)
    asked = lib.get(pid)
    own = client is None
    client = client or _client()
    try:
        res = await Resolver(client)._dblp_resolved(dblp_key, dblp_key.startswith("journals/corr/"))
    finally:
        if own:
            await client.aclose()
    res = replace(res, match={"found_by": found_by, "at": time.time()})
    with pending:
        meta = lib.get(pid)
        if bib_store.paper_identity(meta) != bib_store.paper_identity(asked):
            raise ValueError(tr("library.paperChanged"))  # picked for the paper's earlier identifiers
        if target is not None:
            _same_target(meta, target)
        if check is not None:
            check(meta)
        old = meta.get("bib") or {}
        old_alts = [a for a in old.get("alternates") or [] if a.get("key") != dblp_key]
        prev = old.get("record") or {}
        if prev.get("dblp_key") and prev["dblp_key"] != dblp_key and not prev["dblp_key"].startswith("journals/corr/"):
            old_alts.insert(0, {"key": prev["dblp_key"], "title": prev.get("title", ""), "year": prev.get("year", ""),
                                "venue": prev.get("venue_short", ""), "type": prev.get("type", "")})
        apply_resolved(lib, cfg, meta, res)
        meta["bib"]["alternates"] = old_alts
        if after is not None:
            after(meta)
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
            await pacing.ARXIV.wait()  # the PDF is an arXiv request too: paced like the metadata one
            pdf = (await client.get(f"https://arxiv.org/pdf/{arx}")).content
            meta = lib.create_paper({"title": m["title"], "authors": m["authors"], "year": m["year"],
                                     "abstract": m["abstract"], "arxiv_id": arx, "doi": m.get("doi", ""),
                                     "id_title": m["title"], "id_from": {"arxiv_id": "import", "doi": "arxiv",
                                                                        "title": "arxiv"},
                                     "url": f"https://arxiv.org/abs/{arx}",
                                     "folders": [folder] if folder else []}, pdf if pdf[:4] == b"%PDF" else None)
        elif doi:
            dup = lib.find_duplicate(doi=doi)
            if dup:
                return _file_into(lib, dup, folder) | {"duplicate": True}
            meta = lib.create_paper({"doi": doi, "url": f"https://doi.org/{doi}", "id_from": {"doi": "import"},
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
            set_identifiers(lib, meta, source="pdf", arxiv_id=s.get("arxiv_id") or None, doi=s.get("doi") or None)
        if s.get("title"):  # the title read from the PDF is the paper's own (lookups search with it)
            meta = set_identifiers(lib, lib.get(meta["id"]), source="pdf", title=s["title"])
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


async def paper_title(meta: dict, r: Resolver, arxiv: dict | None = None,
                      arxiv_error=None, lib: Library | None = None) -> tuple[str, str, dict | None]:
    """The title a lookup searches with, where it came from, and arXiv's metadata if it was fetched for it.
    The paper's own title (identity.json, with its source) when there is one; the displayed title follows the entry
    we took, so searching with it would favour our own earlier choice. A paper from before 0.3.0 has none: its arXiv
    title when it has an arXiv id and arXiv answers (`arxiv`: already fetched, e.g. for "check all"); for one still
    unresolved, the title read from its PDF now (with `lib`) when the stored title is an older reading of it that
    lost letters or words (every stored word is in the new one: "RIORS IN IME" in "PRIORS IN TIME"), so a title the
    user typed stays; otherwise the stored title, as before ("stored")."""
    if meta.get("id_title"):
        return meta["id_title"], (meta.get("id_from") or {}).get("title") or "stored", None
    if meta.get("arxiv_id") and arxiv_error is None:
        try:
            m = arxiv if arxiv else await r.arxiv_meta(meta["arxiv_id"])
            if m.get("title"):
                return m["title"], "arxiv", m
        except (SourceUnavailable, ValueError):
            pass
    if lib is not None and meta.get("has_pdf") and (meta.get("bib") or {}).get("status", "unresolved") == "unresolved":
        try:
            t = sniff(lib.pdf_path(meta["id"])).get("title") or ""
        except Exception:  # an unreadable PDF: the stored title, as before
            t = ""
        words = lambda x: re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", x).lower())
        stored, now = words(meta.get("title", "")), "".join(words(t))
        if stored and words(t) != stored and all(w in now for w in stored):
            return t, "pdf", None
    return meta.get("title", ""), "stored", None


def preprint_arxiv_id(meta: dict) -> str:
    """The arXiv id a published-version check asks arXiv and Crossref about: the paper's own, or else the one of
    the preprint entry being checked (a dblp CoRR record's eprint or arXiv DOI, an arXiv record's id). A paper
    imported from a PDF without the arXiv stamp has no own id, yet its entry is that arXiv preprint; the check is
    about that entry, and the id is only asked about, never stored as the paper's own."""
    if meta.get("arxiv_id"):
        return meta["arxiv_id"]
    own = re.match(r"(?i)10\.48550/arxiv\.(.+)$", (meta.get("doi") or "").strip())
    if own:
        return find_arxiv_id(own.group(1)) or ""
    b = meta.get("bib") or {}
    rec = b.get("record") or {}
    if not b.get("is_preprint") or not rec:
        return ""
    for v in (rec.get("eprint"), rec.get("arxiv_id"), rec.get("doi"), rec.get("volume")):
        found = find_arxiv_id(str(v or "").replace("abs/", ""))
        if found:
            return found
    return ""


def paper_doi(lib: Library, meta: dict) -> str:
    """The paper's own DOI for a lookup (bib_store.own_doi), never one copied from a record we matched. For an
    identity.json from before 0.3.0, a DOI some record of the paper has is still the paper's own when its PDF
    shows it on page 1 (read locally, only in that case)."""
    doi = bib_store.own_doi(meta)
    if doi or not meta.get("doi") or (meta.get("id_from") or {}).get("doi") or not meta.get("has_pdf"):
        return doi
    try:
        found = sniff(lib.pdf_path(meta["id"])).get("doi") or ""
    except Exception:  # an unreadable PDF shows nothing
        return ""
    return meta["doi"] if found.lower() == meta["doi"].lower() else ""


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
            dup = set_identifiers(lib, dup, source=(meta.get("id_from") or {}).get("arxiv_id") or "import",
                                  arxiv_id=meta["arxiv_id"])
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


def export_bib(lib: Library, folder: str | None = None, include_sub: bool = True,
               pids: set[str] | None = None) -> str:
    """The stored entries, sorted by key: of a folder, of the papers `pids`, or of the whole library."""
    ids = lib.descendants(folder) if (folder and include_sub) else ({folder} if folder else None)
    entries = []
    for p in lib.papers():
        raw = p.get("bib", {}).get("raw")
        if not raw:
            continue
        if ids is not None and not (set(p.get("folders", [])) & ids):
            continue
        if pids is not None and p["id"] not in pids:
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
        lib.cache_blob(pid, "references", data)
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
        lib.cache_blob(pid, "equations", data)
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


# ---------------- a .bib file the user already cites from (roadmap 14) ----------------
# The preview's plan, with the records the sources gave, stays in this process for a while (never in the library);
# applying it takes only the plan's id and the user's choices, never records or BibTeX from the client.
IMPORTS: dict[str, dict] = {}
IMPORT_TTL = 3600
IMPORT_MAX = 4
MAX_BIB_CHARS = 5_000_000
ACTIONS = ("add", "paste", "file", "rename", "skip")


def _library_id(lib: Library) -> str:
    """The library a preview was made for: its folder, resolved (a plan applies only there)."""
    try:
        return str(lib.root.resolve())
    except OSError:
        return str(lib.root)


def _keep_imports() -> None:
    now = time.time()
    for k in [k for k, v in IMPORTS.items() if now - v["at"] > IMPORT_TTL]:
        IMPORTS.pop(k, None)
    while len(IMPORTS) >= IMPORT_MAX:
        IMPORTS.pop(min(IMPORTS, key=lambda k: IMPORTS[k]["at"]))


def _paper_ref(p: dict, by: str = "", score: float | None = None) -> dict:
    out = {"id": p["id"], "key": (p.get("bib") or {}).get("key", ""), "title": p.get("title", ""),
           "year": p.get("year", "")}
    if by:
        out["by"] = by
    if score is not None:
        out["score"] = round(score, 3)
    return out


def _pasted_problem(b) -> str:
    """Why the entry couldn't be stored as written ("" when it can)."""
    e = parse_entry(b.standalone)
    if not e:
        return tr("bib.unparsable")
    try:
        validate_entry(e)
    except ValueError as err:
        return str(err)
    return ""


def _import_row(b, idx, keys_seen: dict[str, int]) -> dict:
    """What the file's entry is, without asking anyone: in the library already (and under which key), or new."""
    from .bib import bib_import as bi
    if not b.type:
        return {"i": b.index, "kind": "unreadable", "key": b.key, "raw": b.raw, "problems": [b.error],
                "actions": ["skip"], "action": "skip"}
    f = b.fields
    row = {"i": b.index, "key": b.key, "type": b.type, "title": strip_latex(f.get("title", "")),
           "authors": bi.authors(f), "year": bi.year(f), "raw": b.raw, "doi": bi.doi(b.ident), "arxiv_id": bi.arxiv_id(b.ident),
           "problems": [], "notes": []}
    if b.crossref_missing:
        row["problems"].append("crossref_missing")
    if b.undefined:
        row["problems"].append("undefined_macro")
        row["undefined"] = b.undefined
    bad = _pasted_problem(b)
    if bad:  # why it can't be kept as written; a problem only where that is what would happen (_finish_new)
        row["invalid"] = bad
    if b.key in keys_seen:
        row["problems"].append("dup_key")
        row["dup_of"] = keys_seen[b.key]
    else:
        keys_seen[b.key] = b.index
    if b.crossref_parent:
        if bad:
            row["problems"].append("invalid")
        row.update(kind="parent", actions=["skip"] + ([] if bad else ["paste"]), action="skip")
        return row
    hit = bi.library_match(idx, f, b.ident)
    if hit and hit[2] >= 0.93:
        _import_in_library(row, idx, idx.papers[hit[0]], hit[1], hit[2])
        return row
    if hit:  # grey zone (0.75-0.93) or same title by other people: the user decides
        row["problems"].append("similar")
        row["similar"] = _paper_ref(idx.papers[hit[0]], hit[1], hit[2])
    if not re.match(r"^[A-Za-z0-9_:\-./+]+$", b.key):
        row["problems"].append("bad_key")
    other = idx.by_key.get(b.key)
    if other:
        row["problems"].append("key_taken")
        row["key_owner"] = _paper_ref(idx.papers[other])
    elif b.key in idx.trashed_keys:  # a paper in the trash can be restored: its key stays its own
        row["problems"].append("key_trashed")
        row["key_owner"] = _paper_ref(idx.trashed_keys[b.key]) | {"trashed": True}
    row.update(kind="new", found=None)
    return row


def _paper_seen(p: dict) -> dict:
    """What a preview row says about a library paper: its key and identity. Applying acts on it only if unchanged."""
    b = p.get("bib") or {}
    rec = b.get("record") or {}
    return {"key": b.get("key", ""), **bib_store.paper_identity(p), "dblp_key": rec.get("dblp_key", ""),
            "record_doi": (rec.get("doi") or "").lower()}


def _import_in_library(row: dict, idx, p: dict, by: str, score: float) -> None:
    lib_key = (p.get("bib") or {}).get("key", "")
    row.update(kind="in_library", library=_paper_ref(p, by, score), key_state="same" if lib_key == row["key"] else "other")
    actions = ["file", "skip"]
    owner = idx.by_key.get(row["key"])
    if row["key_state"] == "other" and (owner is None or owner == p["id"]) and "dup_key" not in row["problems"]:
        actions.append("rename")  # the library paper takes the user's key, only when the user asks
    row.update(actions=actions, action="file")


# notes of a lookup that mean a source couldn't be asked (not "no", and not "it said something else")
_OUTAGE_NOTES = {"source.connectFailed", "source.badStatus", "source.badStatusType", "source.unparsable",
                 "dblp.tooMany", "bibImport.lookupFailed"}
# notes of a record found by its title that resolver.title_match_conflict rejected, by reason
_CONFLICT_NOTES = {"bib.doiMismatch": "doi", "bib.arxivMismatch": "arxiv_id", "bib.authorsMismatch": "authors"}


def _note_key(n) -> str:
    return getattr(n, "key", "")


def _finish_new(row: dict) -> None:
    """Default action and allowed actions of a new entry, after the lookup."""
    can_paste = not row.get("invalid")
    if not can_paste and row.get("found") != "resolved":  # it would be kept as written: say why it can't be
        row["problems"].append("invalid")
    actions = (["add"] if row.get("found") in ("resolved", "review") else []) + (["paste"] if can_paste else []) + ["skip"]
    blocked = {"dup_key", "dup_in_file", "similar", "key_taken", "key_trashed", "bad_key"} & set(row["problems"])
    if blocked:
        action = "skip"
    elif row.get("found") == "resolved":
        action = "add"
    else:  # not found, couldn't ask, or a record that doesn't (or can't) be this entry's: kept as written
        action = "paste" if can_paste else "skip"
    row.update(actions=actions, action=action)


async def preview_bib_import(lib: Library, cfg: dict, text: str, name: str = "", client=None):
    """Read a .bib file and say what importing it would do, entry by entry (NDJSON events; nothing is written).
    Entries already in the library are matched by code (DOI, arXiv id, title + first author); the others are
    looked up one after another with the same resolver as every import, paced (bib/pacing.py). No decision
    model is asked: a bulk import is code only."""
    from .bib import bib_import as bi
    from .bib import pacing
    if len(text) > MAX_BIB_CHARS:
        raise ValueError(tr("bibImport.tooLarge"))
    lib.check_writable()  # nothing could be kept: don't ask anyone
    f = bi.parse_file(text)
    if not f.blocks:
        raise ValueError(tr("bibImport.noEntries"))
    idx = bi.LibIndex.build(lib.papers(), lib.trashed())
    keys_seen: dict[str, int] = {}
    rows = [_import_row(b, idx, keys_seen) for b in f.blocks]
    todo = [r for r in rows if r.get("kind") == "new"]
    yield {"t": "status", "text": tr("bibImport.read", entries=len(f.entries), lookups=len(todo)), "n": 0,
           "total": len(todo)}
    resolved: dict[int, Resolved] = {}
    works: dict[str, int] = {}
    own = client is None
    client = client or _client()
    try:
        r = Resolver(client)  # no verifier: a bulk import asks no decision model
        for n, row in enumerate(todo, 1):
            yield {"t": "status", "text": tr("bibImport.looking", n=n, total=len(todo), title=row["title"] or row["key"]),
                   "n": n, "total": len(todo)}
            await pacing.BIB_IMPORT.wait()
            b = f.blocks[row["i"]]
            try:
                res = await r.resolve(title=row["title"], doi=row["doi"], arxiv_id=row["arxiv_id"],
                                      authors=row["authors"], year=row["year"])
            except Exception as e:  # one entry's failure doesn't stop the others; it is "couldn't ask"
                res, r.notes = None, [tr("bibImport.lookupFailed", error=type(e).__name__)]
            row["notes"] = list(r.notes)  # translatable texts: shown in the reader's language, stored as keys
            if res is None:
                conflict = next((_CONFLICT_NOTES[_note_key(x)] for x in r.notes if _note_key(x) in _CONFLICT_NOTES), "")
                if any(_note_key(x) in _OUTAGE_NOTES for x in r.notes):
                    row["found"] = "failed"
                elif conflict:  # a record was found by title and rejected: the reason is in the notes
                    row.update(found="rejected", conflict=conflict)
                else:
                    row["found"] = "not_found"
                _finish_new(row)
                continue
            rec = res.record
            pid = bi.record_match(idx, rec)
            if pid:
                row["problems"] = [p for p in row["problems"] if p != "similar" and not (
                    p == "key_taken" and row.get("key_owner", {}).get("id") == pid)]
                _import_in_library(row, idx, idx.papers[pid], "record", 1.0)
                continue
            ids_agree = (row["doi"] and (rec.get("doi") or "").lower() == row["doi"]) or \
                (row["arxiv_id"] and re.sub(r"v\d+$", "", (rec.get("eprint") or "").lower()) == row["arxiv_id"].lower())
            # a record must carry the entry's title: >= 0.93, or >= 0.75 when an identifier of the entry led to it
            # (a published version may reword the title); then the same first author and a close year
            # and never contradict the entry (resolver.title_match_conflict, the rule every lookup by title follows):
            # such a record is not offered at all
            conflict = title_match_conflict(rec, authors=row["authors"], doi=row["doi"], arxiv_id=row["arxiv_id"])
            if conflict:
                row.update(found="rejected", conflict=conflict,
                           notes=row["notes"] + [Resolver._conflict_note(conflict, rec, row["doi"], row["arxiv_id"])])
                _finish_new(row)
                continue
            score = title_match(row["title"], rec.get("title", ""))
            ok = score >= 0.93 or (ids_agree and score >= 0.75)
            row["found"] = "resolved" if ok and bi.years_close(row["year"], rec) else "review"
            for w in (rec.get("doi", "").lower(), rec.get("dblp_key", ""), (rec.get("eprint") or "").lower()):
                if w and w in works:
                    row["problems"].append("dup_in_file")
                    row["dup_of"] = works[w]
                    break
            for w in (rec.get("doi", "").lower(), rec.get("dblp_key", ""), (rec.get("eprint") or "").lower()):
                if w:
                    works.setdefault(w, row["i"])
            resolved[row["i"]] = res
            raw, _ = render_full(rec, row["key"] or "snowlit", **bib_style(cfg))
            row.update(source=res.status, is_preprint=res.is_preprint, source_url=res.source_url,
                       record={k: rec.get(k, "") for k in ("title", "year", "booktitle", "journal", "doi", "eprint")}
                       | {"authors": list(rec.get("authors") or [])},
                       rendered=set_key(raw, row["key"] or "snowlit"))
            _finish_new(row)
    finally:
        if own:
            await client.aclose()
    _keep_imports()
    iid = f"imp{int(time.time() * 1000):x}{len(IMPORTS)}"
    seen = {r["i"]: _paper_seen(idx.papers[r["library"]["id"]]) for r in rows
            if r.get("kind") == "in_library" and r["library"]["id"] in idx.papers}
    IMPORTS[iid] = {"at": time.time(), "name": name, "blocks": f.blocks, "rows": rows, "resolved": resolved,
                    "library": _library_id(lib), "seen": seen}
    yield {"t": "done", "result": {"id": iid, "name": name, "rows": rows, "summary": _import_summary(rows),
                                   "strings": len(f.strings), "preambles": f.preambles, "comments": f.comments}}


def _import_summary(rows: list[dict]) -> dict:
    s = {"total": len(rows), "resolved": 0, "unresolved": 0, "same_key": 0, "other_key": 0, "conflicts": 0,
         "unreadable": 0}
    for r in rows:
        if r["kind"] == "unreadable":
            s["unreadable"] += 1
        elif r["kind"] == "in_library":
            s["same_key" if r["key_state"] == "same" else "other_key"] += 1
        elif r["kind"] == "new" and r.get("found") == "resolved":
            s["resolved"] += 1
        elif r["kind"] == "new" and "paste" in r["actions"]:  # no verified record, and it can be kept as written
            # (one that can't is a conflict: _finish_new says "invalid" exactly where it would be kept as written)
            s["unresolved"] += 1
        if {"dup_key", "dup_in_file", "similar", "key_taken", "key_trashed", "bad_key", "invalid"} & set(r.get("problems") or []):
            s["conflicts"] += 1
    return s


async def apply_bib_import(lib: Library, cfg: dict, iid: str, choices: dict | None = None, keep_keys: bool = True,
                           folder: str | None = None, fetch_pdfs: bool = False, client=None):
    """Carry out a preview the user reviewed (NDJSON events). Only what the preview found is used: records from
    the sources, the file's own text. New papers keep the user's citation key unless the user said otherwise; a
    paper already in the library keeps its key unless the user chose to rename it (rename_key)."""
    from .bib import bib_import as bi
    from .bib import pacing
    plan = IMPORTS.get(iid)
    if not plan:
        raise ValueError(tr("bibImport.expired"))
    if plan.get("library") != _library_id(lib):
        # made for another library (the server switched since): its entries never go into this one
        raise ValueError(tr("bibImport.otherLibrary"))
    lib.check_writable()
    if folder and not any(x["id"] == folder for x in lib.folders()):
        raise ValueError(tr("server.notFound"))
    choices = {int(k): v for k, v in (choices or {}).items()}
    idx = bi.LibIndex.build(lib.papers(), lib.trashed())  # the library may have changed since the preview
    out = {"added": [], "pasted": [], "filed": [], "renamed": [], "skipped": [], "failed": [], "key_report": [],
           "pdfs": {"fetched": 0, "failed": [], "skipped": []}}
    pdfs: list[tuple[str, str]] = []
    rows = plan["rows"]
    for n, row in enumerate(rows, 1):
        c = choices.get(row["i"]) or {}
        action = c.get("action") or row["action"]
        keep = bool(c.get("keep_key", keep_keys))
        if action not in ACTIONS or action not in row["actions"]:
            out["failed"].append({"i": row["i"], "key": row["key"], "message": tr("bibImport.badAction")})
            continue
        if action != "skip":
            yield {"t": "status", "text": tr("bibImport.applying", n=n, total=len(rows), key=row["key"]), "n": n,
                   "total": len(rows)}
        try:
            if action == "skip":
                out["skipped"].append(row["i"])
            elif action in ("file", "rename"):
                pid = row["library"]["id"]
                try:
                    if pid not in idx.papers:
                        raise KeyError(pid)
                    with lib.locked(pid):  # the paper as it is now, not as the preview saw it
                        cur = lib.get(pid)
                        if _paper_seen(cur) != plan.get("seen", {}).get(row["i"]):
                            raise ValueError(tr("bibImport.paperChanged", key=(cur.get("bib") or {}).get("key", "")))
                        if action == "rename":
                            before = (cur.get("bib") or {}).get("key", "")
                            rename_key(lib, pid, row["key"])
                            out["renamed"].append({"i": row["i"], "id": pid, "from": before, "to": row["key"]})
                        if folder:
                            _file_into(lib, cur, folder)
                            out["filed"].append({"i": row["i"], "id": pid})
                except KeyError:  # trashed (or gone) since the preview: skipped, and said
                    trashed = (lib.root / "trash" / pid).is_dir()
                    raise ValueError(tr("bibImport.gone") if trashed else tr("bibImport.changed")) from None
            else:
                meta = _import_new(lib, cfg, plan, row, action, keep, folder, idx)
                out["added" if action == "add" else "pasted"].append({"i": row["i"], "id": meta["id"],
                                                                      "key": meta["bib"].get("key", "")})
                arx = meta.get("arxiv_id") or ((meta["bib"].get("record") or {}).get("eprint") or "")
                if fetch_pdfs and arx and not meta.get("has_pdf"):
                    pdfs.append((meta["id"], re.sub(r"v\d+$", "", arx)))
        except LibraryReadOnly:
            raise
        except (ValueError, KeyError) as e:
            out["failed"].append({"i": row["i"], "key": row["key"], "message": str(e)})
            if row["kind"] == "in_library" and action in ("file", "rename"):
                continue  # refused: the paper changed or is gone, so its keys are not reported from the old plan
        if row["kind"] == "in_library" and row["key_state"] == "other" and action != "rename":
            out["key_report"].append({"i": row["i"], "key": row["key"], "library_key": row["library"]["key"],
                                      "id": row["library"]["id"], "title": row["library"]["title"]})
    if pdfs:
        own = client is None
        client = client or _client()
        try:
            for n, (pid, arx) in enumerate(pdfs, 1):
                yield {"t": "status", "text": tr("bibImport.fetchingPdf", n=n, total=len(pdfs), id=arx), "n": n,
                       "total": len(pdfs)}
                await pacing.ARXIV.wait()  # arXiv asks for one request every three seconds, PDFs included
                try:
                    r = await client.get(f"https://arxiv.org/pdf/{arx}")
                    if r.status_code != 200 or r.content[:4] != b"%PDF":
                        raise ValueError(tr("source.badStatus", source="arXiv", status=r.status_code))
                    with lib.locked(pid):  # a PDF that arrived meanwhile (the user's, or by sync) is never replaced
                        if lib.get(pid).get("has_pdf") or lib.pdf_path(pid).exists():
                            out["pdfs"]["skipped"].append({"id": pid, "arxiv_id": arx, "message": tr("bibImport.pdfKept")})
                            continue
                        lib.attach_pdf(pid, r.content)
                    out["pdfs"]["fetched"] += 1
                except LibraryReadOnly:
                    raise
                except Exception as e:  # one PDF's failure doesn't stop the others
                    out["pdfs"]["failed"].append({"id": pid, "arxiv_id": arx,
                                                  "message": str(e) if isinstance(e, ValueError) else type(e).__name__})
        finally:
            if own:
                await client.aclose()
    yield {"t": "done", "result": out}


def _import_new(lib: Library, cfg: dict, plan: dict, row: dict, action: str, keep: bool, folder: str | None,
                idx) -> dict:
    """One new paper from the file: rendered from the source's record ("add") or stored as written ("paste")."""
    from .bib import bib_import as bi
    b = plan["blocks"][row["i"]]
    res = plan["resolved"].get(row["i"]) if action == "add" else None
    if action == "add" and res is None:
        raise ValueError(tr("bibImport.badAction"))
    # still new? (another import, or an earlier row of this one, may have added it since the preview)
    hit = bi.library_match(idx, b.fields, b.ident)
    if (hit and hit[2] >= 0.93) or (res and bi.record_match(idx, res.record)):
        raise ValueError(tr("bibImport.changed"))
    key = row["key"] if keep else ""
    if key and unique_key(lib, key, "") != key:
        raise ValueError(tr("bib.keyTaken", key=key))
    if action == "paste" and _pasted_problem(b):
        raise ValueError(_pasted_problem(b))
    rec = res.record if res else {}
    meta = lib.create_paper({"title": rec.get("title") or row["title"], "authors": list(rec.get("authors") or row["authors"]),
                             "year": rec.get("year") or row["year"], "folders": [folder] if folder else []}, None)
    try:
        # the paper's own identifiers and title are the entry's; a record's stay in bib.record
        if row["arxiv_id"] or row["doi"] or row["title"]:
            set_identifiers(lib, meta, source="import", arxiv_id=row["arxiv_id"] or None, doi=row["doi"] or None,
                            title=row["title"] or None)
        meta = bib_store.apply_import(lib, cfg, meta, bib_store.ImportedEntry(b.raw, b.standalone, key), res)
    except Exception:
        lib.delete_paper(meta["id"], permanent=True)  # the paper this row just made, nothing else
        raise
    if res is None:  # kept as written: flagged until the user resolves it (lookup state, in meta.json)
        found = row.get("found") or "not_found"
        meta["bib"]["imported"] = {"at": time.time(), "file": plan.get("name", ""), "found": found}
        meta["bib"]["lookup_error"] = i18n.stored(
                tr("bibImport.review") if found == "review"
            else tr("bibImport.rejected", why="; ".join(row["notes"])) if found == "rejected"
            else (row.get("notes") or tr("bib.notFound")))
    meta = lib.save_meta(meta)
    # the new paper counts from now on for the rows after it
    idx.papers[meta["id"]] = meta
    for k, m in ((meta.get("doi", "").lower(), idx.by_doi), (re.sub(r"v\d+$", "", meta.get("arxiv_id", "").lower()), idx.by_arxiv),
                 ((meta["bib"].get("record") or {}).get("dblp_key", ""), idx.by_dblp), (meta["bib"].get("key", ""), idx.by_key)):
        if k:
            m.setdefault(k, meta["id"])
    idx.by_norm.setdefault(norm_title(meta.get("title", "")), []).append(meta["id"])
    return meta


def cited_keys_report(lib: Library, tex: str) -> dict:
    """Citation keys a .tex file uses, against the library: there, missing, or there under another key (a key
    the paper had before a rename)."""
    from .bib.bib_import import cited_keys
    keys = cited_keys(tex)
    current, renamed = {}, {}
    for p in lib.papers():
        b = p.get("bib") or {}
        if b.get("key"):
            current[b["key"]] = p
        for h in b.get("key_history") or []:
            if h.get("from"):
                renamed.setdefault(h["from"], p)
    rows = []
    for k in keys:
        if k in current:
            rows.append({"key": k, "state": "ok", "paper": _paper_ref(current[k])})
        elif k in renamed:
            rows.append({"key": k, "state": "other_key", "paper": _paper_ref(renamed[k])})
        else:
            rows.append({"key": k, "state": "missing"})
    return {"keys": rows, "missing": sum(r["state"] == "missing" for r in rows),
            "other_key": sum(r["state"] == "other_key" for r in rows)}

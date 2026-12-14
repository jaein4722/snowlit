"""The decision API over a lookup's result (0.3.0): "is this the same paper?" about the one record code settled on,
and "which of these is it?" when code found several. Used only when a Decision API is set for verification
(Settings → AI → Decision API); with it off nothing here runs and lookups behave as before.

Code decides first and always wins: a record found by the paper's own DOI or arXiv id is never asked about; a pick
whose authors don't agree with ours or whose identifiers contradict the paper's is never taken; the model's answer
is kept only as the API, the model and a probability. Nothing here writes bibliographic data itself: entries change
through bib_store (apply_resolved, apply_dblp_key) from records fetched again from dblp / Crossref / arXiv.

One state per paper, lookup state in meta.json (`bib.review`), read by the BibTeX panel and the library list alike:
  state      check          code settled on one record found by title; written as usual, the user may ask the model
             doubted        the model rated the written entry below the threshold: kept, marked; list and revert offered
             confirmed      the model rated it at or above the threshold (or picked it from the list)
             kept           the user chose "Keep as is"
             choose         several records (or the only one was not taken): the list is the user's to pick from
             picked         the user took a record from the list
             settled_by_id  found by the paper's own DOI or arXiv id, every source answering: nothing to ask
             unavailable    a source couldn't be asked (lookup_error says why) and the entry is a fallback (the
                            arXiv record, or the DOI's alone) or there is none: never shown as settled; look up again
  ours       the paper's own metadata at lookup time (what the model compares with; the entry overwrites the paper's
             title and authors once it is written)
  about      the written entry the state is about: dblp key / DOI / title
  score, authors, found_by   code facts about it (title similarity, author check, how it was found)
  candidates records the list offers: key, title, venue, year, type, score, authors, found_by, why, and p when asked
  newer      a later lookup found this record (dblp key) while the user's chosen one stayed (offer_newer)
  decision   the model's last answer: by (API, model), p, at, answer (yes | no | pick | none | failed), key, and
             lookup_error (why it couldn't be asked) or blocked (a code check refused its pick)
"""
from __future__ import annotations

import copy
import re
import time
from dataclasses import replace

from . import i18n
from .ai import decisions
from .bib.bib_store import UserPaste, apply_paste, apply_resolved, paper_identity, pin_choice
from .bib.dblp import SourceUnavailable, is_corr
from .bib.resolver import Resolved, Resolver
from .i18n import t as tr
from .storage import Library

ACTIVE = ("check", "doubted", "choose", "unavailable")      # states that ask something of the user
CARRY = ("kept", "confirmed", "picked", "doubted")  # answers kept when a lookup writes the same record again
BY_ID = ("doi", "arxiv_id")                  # found by the paper's own identifier: never asked
LIST_WHY = ("taken", "alternate", "not_taken", "grey_zone", "rejected")  # considered records the list may offer


def verifier(cfg: dict) -> decisions.Use | None:
    try:
        return decisions.use(cfg, "verify")
    except decisions.DecisionError:
        return None


def _now() -> float:
    return round(time.time(), 3)


def _entry_of(res: Resolved) -> dict:
    return _entry_of_record(res.record, res.status, res.is_preprint)


def _entry_of_record(r: dict, status: str, preprint: bool | None = None) -> dict:
    key = r.get("dblp_key", "")
    if preprint is None:
        preprint = status == "arxiv" or bool(r.get("informal")) or key.startswith("journals/corr/")
    return {"key": key, "doi": r.get("doi", ""), "eprint": re.sub(r"v\d+$", "", r.get("eprint") or ""),
            "title": r.get("title", ""), "venue": r.get("venue_short") or r.get("booktitle") or r.get("journal") or "",
            "year": r.get("year", ""), "status": status, "preprint": bool(preprint)}


IDS = ("key", "doi", "eprint")  # what identifies a record, most specific first


def _same(a: dict | None, b: dict | None) -> bool:
    """Two entries are the same record, compared like with like: by the first identifier both have (dblp key, DOI,
    arXiv id). A record with an identifier is never the same as one without, and a preprint never the same as a
    published record, whatever their titles; only two records without any identifier are compared by title.
    (Entries kept by older versions carry no `preprint`: they are compared by identifiers and title only.)"""
    if not a or not b:
        return False
    if "preprint" in a and "preprint" in b and bool(a["preprint"]) != bool(b["preprint"]):
        return False
    norm = lambda v: str(v).strip().lower()
    for k in IDS:
        if a.get(k) and b.get(k):
            return norm(a[k]) == norm(b[k])
    if any(a.get(k) for k in IDS) or any(b.get(k) for k in IDS):
        return False
    return bool(a.get("title")) and norm(a["title"]) == norm(b.get("title") or "")


def _decision(u: decisions.Use, answer: str, p: float | None = None, key: str = "", error=None) -> dict:
    d = {"by": u.label, "answer": answer, "at": _now()}
    if p is not None:
        d["p"] = round(p, 3)
    if key:
        d["key"] = key
    if error is not None:
        # kept: a message key and safe values (API, HTTP status, error class), never the service's response text
        d["lookup_error"] = i18n.stored(error)  # shown in the reader's language (i18n.MESSAGE_FIELDS)
        if isinstance(error, BaseException) and getattr(error, "safe", None) is not None:
            d["_detail"] = i18n.shown(error)  # the full message, for this response only (store() drops it)
    return d


def _why(e: Exception):
    return e.args[0] if e.args else str(e)


def failed_sources(notes: list) -> list[str]:
    """The sources a lookup couldn't ask, by name ("DBLP", "Crossref", "arXiv"), from its notes; other notes (a
    record that contradicts the paper's identifiers, say) are not failures."""
    out: list[str] = []
    for n in notes:
        if not isinstance(n, i18n.Text):
            continue
        name = "DBLP" if n.key == "dblp.tooMany" else n.values.get("source") if n.key.startswith("source.") else None
        if isinstance(name, str) and name and name not in out:
            out.append(name)
    return out


# ---------------- what code found ----------------
def facts(r: Resolver, res: Resolved | None) -> dict:
    """Code facts of a lookup, from the resolver's list of the records it considered (Resolver.considered) and how
    the written record was found (Resolved.match)."""
    m = (getattr(res, "match", None) or {}) if res is not None else {}
    considered = list(getattr(r, "considered", None) or [])
    taken = (res.record.get("dblp_key") or "") if res is not None else ""
    listed = [dict(c) for c in considered if c.get("key") and c.get("why") in LIST_WHY and not c.get("preprint")
              and c.get("authors") != "differs" and (c.get("score") or 0) >= 0.75 and c.get("type") != "proceedings"]
    return {"found_by": m.get("found_by") or "", "score": m.get("score"), "authors": m.get("authors") or "unchecked",
            "verifier": m.get("verifier"), "taken": taken, "settled": m.get("settled"),
            "others": [c for c in listed if c["key"] != taken], "mine": next((c for c in listed if c["key"] == taken), None)}


def offered(cands: list[dict]) -> list[dict]:
    """The records the model may choose from: only those whose authors agree with ours (a failed or impossible
    author check is never handed to it)."""
    return [c for c in cands if c.get("authors") == "agrees" and c.get("key")][:decisions.MAX_CHOICES]


# ---------------- right after a lookup ----------------
async def decide(cfg: dict, r: Resolver, res: Resolved | None, client,
                 prior: dict | None = None) -> tuple[Resolved | None, dict | None]:
    """Run the decision layer over a lookup's result, as the settings say. -> (record to write, review state).
    The record may be the lookup's own, another one the model picked from the list (only after code checks), the
    paper's arXiv record when the only match was not taken, or None. With verification off: (res, None).
    `prior` is the paper's review before this lookup: when the lookup lands on the record it was about, the user's
    choice or the model's answer stands (nothing asked again)."""
    u = verifier(cfg)
    if u is None:
        return res, None
    if prior and prior.get("state") in CARRY and res is not None and _same(prior.get("about"), _entry_of(res)):
        return res, prior
    f = facts(r, res)
    ours = {k: v for k, v in (r.ours or {}).items() if v}
    base = {"ours": ours, "at": _now()}
    notes = list(getattr(r, "notes", None) or [])
    # couldn't ask is not "settled": the lookup fell back because a source failed (dblp timing out, say)
    unavailable = base | {"state": "unavailable", "found_by": f["found_by"], "lookup_error": i18n.stored(notes),
                          "failed": failed_sources(notes)} | (
        {"about": _entry_of(res)} if res is not None else {})
    if res is not None and f["found_by"] in BY_ID and (f["found_by"] == "doi" or not f["others"]):
        if notes:
            return res, unavailable
        # the paper's own DOI, or its arXiv record with no published record that could be it: nothing to ask
        return res, base | {"state": "settled_by_id", "found_by": f["found_by"], "about": _entry_of(res)}
    titled = res is not None and not res.is_preprint and f["found_by"] not in BY_ID and f["found_by"] != ""
    about = base | ({"about": _entry_of(res), "score": f["score"], "authors": f["authors"], "found_by": f["found_by"]}
                    if res is not None else {})
    if titled and (f["settled"] is True or not f["others"]):  # code settled on this one record
        state = about | {"state": "check"}
        if f["verifier"]:  # the resolver already asked about this unclear match, and accepted it
            v = f["verifier"]
            return res, state | {"state": "confirmed",
                                 "decision": {"by": v.get("by", u.label), "answer": "yes", "p": v.get("p"), "at": _now()}}
        if not u.check_every:
            return res, state
        cand = {"title": res.record.get("title", ""), "authors": res.record.get("authors") or [],
                "year": res.record.get("year", ""), "venue": _entry_of(res)["venue"], "type": res.record.get("type", ""),
                "doi": res.record.get("doi", "")}
        try:
            p = await decisions.same_paper(u, ours, cand, client)
        except decisions.DecisionError as e:  # couldn't ask: written as code found it, and said so
            return res, state | {"decision": _decision(u, "failed", error=e)}
        if p >= u.threshold:
            return res, state | {"state": "confirmed", "decision": _decision(u, "yes", p)}
        # not taken: the record goes to the list, with its probability; the paper keeps its arXiv record (or nothing)
        mine = dict(f["mine"] or {"key": f["taken"], "title": cand["title"], "venue": cand["venue"],
                                  "year": cand["year"], "type": cand["type"], "score": f["score"],
                                  "authors": f["authors"], "found_by": f["found_by"]})
        mine.update(p=round(p, 3), why="not_taken")
        # a record without a dblp key (found through Crossref) can't be offered for "Use": not listed
        state = base | {"state": "choose", "candidates": [mine] if mine.get("key") else [],
                        "decision": _decision(u, "no", p, key=mine.get("key", ""))}
        return await _fallback(r, ours), state
    cands = ([dict(f["mine"]) | {"why": "taken"}] if f["mine"] else []) + f["others"]
    if not cands:
        if titled:
            return res, about | {"state": "check"}
        return res, unavailable if notes else None
    state = about | {"state": "choose", "candidates": cands}
    if not u.choose_auto or not offered(cands):
        return res, state
    picked, state = await _choose(u, r, ours, state, client, res)
    return (picked or res), state


async def _fallback(r: Resolver, ours: dict) -> Resolved | None:
    """The paper's own arXiv record (found by its id, nothing to decide), when it has one."""
    aid = ours.get("arxiv_id")
    if not aid:
        return None
    try:
        return Resolved(await r.arxiv_record(aid), "arxiv", f"https://arxiv.org/abs/{aid}", True)
    except (SourceUnavailable, ValueError):
        return None


async def _choose(u: decisions.Use, r: Resolver, ours: dict, state: dict, client,
                  current: Resolved | None = None) -> tuple[Resolved | None, dict]:
    """Ask which_record over the offered candidates. A pick is taken only when its probability clears the threshold
    and its record passes the identifier check; otherwise the list stays the user's. `current` is the lookup's own
    record, reused (with how it was found) when the model picks it."""
    offer = offered(state["candidates"])
    try:
        # the model sees each candidate's authors, as code fetched them for its check (asked once per lookup)
        await r._authors_of([c["key"] for c in offer])
    except SourceUnavailable:
        pass  # asked without them; the author check that let them be offered was already done by code
    try:
        pk = await decisions.choose(u, ours, [_with_authors(c, r) for c in offer], client)
    except decisions.DecisionError as e:
        return None, state | {"decision": _decision(u, "failed", error=e)}
    for i, p in pk.probabilities.items():
        if i is not None:
            for c in state["candidates"]:
                if c["key"] == offer[i]["key"]:
                    c["p"] = round(p, 3)
    if pk.index is None:
        return None, state | {"decision": _decision(u, "none", pk.probability)}
    key = offer[pk.index]["key"]
    decision = _decision(u, "pick", pk.probability, key=key)
    if pk.probability is None or pk.probability < u.threshold:
        return None, state | {"decision": decision}
    chosen = next(c for c in state["candidates"] if c["key"] == key)
    if current is not None and current.record.get("dblp_key") == key:
        res = current
    else:
        try:
            res = await r._dblp_resolved(key, is_corr(key))
        except (SourceUnavailable, LookupError) as e:
            return None, state | {"decision": decision | {"lookup_error": i18n.stored(_why(e))}}
    res = replace(res, match=_match_of(r, res, chosen, u, pk.probability))
    if not r._agrees(res, ours.get("doi", "") if not (ours.get("doi") or "").startswith("10.48550/") else "",
                     ours.get("arxiv_id", "")):
        return None, state | {"decision": decision | {"blocked": "id_mismatch"}}
    return res, state | {"state": "confirmed", "decision": decision, "about": _entry_of(res),
                         "score": chosen.get("score"), "authors": chosen.get("authors"),
                         "found_by": chosen.get("found_by", "")}


def _match_of(r: Resolver, res: Resolved, chosen: dict, u: decisions.Use, p: float) -> dict:
    """bib.json `match` for a record the model picked: code facts as for any lookup, and the model's answer as
    evidence (API, model, probability)."""
    if res.match:
        m = dict(res.match)
    elif getattr(r, "considered", None):
        m = r.match_summary("title", res.record)
    else:  # asked later from the list ("Let <model> decide"): the facts kept with the list
        m = {"found_by": chosen.get("found_by", ""), "score": chosen.get("score"),
             "authors": chosen.get("authors") or "unchecked", "settled": False, "considered": [], "at": time.time()}
    m["verifier"] = {"by": u.label, "p": round(p, 3)}
    return m


def _with_authors(c: dict, r: Resolver) -> dict:
    """A candidate as the model sees it: public metadata, with the author list code fetched for its check."""
    a = (getattr(r, "_authors", None) or {}).get(c["key"])
    return {k: c.get(k) for k in ("title", "venue", "year", "type")} | ({"authors": a} if a else {})


def reconcile(state: dict | None, prior: dict | None, meta: dict, res: Resolved | None) -> dict | None:
    """The review must describe the entry the paper actually has. A lookup's record is not always written (an
    existing published entry is kept over a preprint, an incomplete record is refused): then the new state, which is
    about that record, gives way to what is true of the entry that stayed."""
    if state is None:
        return None
    if state.get("state") == "unavailable":  # about the lookup, whichever entry stayed
        return state
    b = meta.get("bib") or {}
    rec = b.get("record") or {}
    entry = _entry_of_record(rec, b.get("status", ""), b.get("is_preprint")) if rec else None
    d = state.get("decision") or {}
    if state.get("state") == "choose" and d.get("answer") == "no" and d.get("key") and \
            entry and entry.get("key") == d["key"]:
        # the model rated the record the paper already has below the threshold: it stays, marked
        return state | {"state": "doubted", "about": entry}
    if res is None or (entry and _same(entry, _entry_of(res))):
        return state
    if state.get("state") == "choose":
        return {k: v for k, v in state.items() if k not in ("about", "score", "authors", "found_by")}
    return prior if prior and entry and _same(prior.get("about"), entry) else None


def same_record(bib: dict, res: Resolved) -> bool:
    """The paper's entry (bib.json fields) and a lookup's record are the same record (_same)."""
    rec = bib.get("record") or {}
    return bool(rec) and _same(_entry_of_record(rec, bib.get("status", ""), bib.get("is_preprint")), _entry_of(res))


def offer_newer(prior: dict | None, meta: dict, r: Resolver, res: Resolved | None) -> dict | None:
    """A lookup over a record the user chose (bib_store.pinned) found another one: the user's record stays, and
    code's newer result joins the list with Use (state kept as the user left it, `newer` naming it). Found
    nothing new, or nothing with a dblp key to offer: the review stays as it was."""
    b = meta.get("bib") or {}
    if res is None or same_record(b, res) or not res.record.get("dblp_key"):
        return prior
    key = res.record["dblp_key"]
    s = dict(prior) if prior else {"state": "picked", "ours": {k: v for k, v in (r.ours or {}).items() if v},
                                   "about": _entry_of_record(b["record"], b.get("status", ""), b.get("is_preprint"))}
    if s.get("state") in ACTIVE:  # the record in use is the user's choice: nothing is waiting on them
        s["state"] = "picked"
    cands = [dict(c) for c in s.get("candidates") or []]
    if key not in {c.get("key") for c in cands}:
        f = facts(r, res)
        m = res.match or {}
        c = f["mine"] or {"key": key, "title": res.record.get("title", ""), "venue": _entry_of(res)["venue"],
                          "year": res.record.get("year", ""), "type": res.record.get("type", ""),
                          "score": m.get("score"), "authors": m.get("authors") or "unchecked",
                          "found_by": m.get("found_by") or ""}
        cands.append(dict(c) | {"why": "newer"})
    return s | {"candidates": cands, "newer": key, "newer_at": _now()}


def store(meta: dict, state: dict | None) -> str | None:
    """Keep the state with the paper (meta.json; save_meta writes it). -> the live-only detail of a failed call,
    which is never kept (see _save)."""
    detail = ((state or {}).get("decision") or {}).pop("_detail", None)
    b = meta.setdefault("bib", {})
    if state is None:
        b.pop("review", None)
    else:
        b["review"] = state
    return detail


def _save(lib: Library, meta: dict, state: dict) -> dict:
    """Store the state and save; the response (not the library) also carries a failed call's full message."""
    detail = store(meta, state)
    out = lib.save_meta(meta)
    if detail and ((out.get("bib") or {}).get("review") or {}).get("decision"):
        out["bib"]["review"]["decision"]["detail"] = detail
    return out


# ---------------- the user's actions (BibTeX panel and library list) ----------------
def _state(meta: dict) -> dict:
    s = (meta.get("bib") or {}).get("review")
    if not s:
        raise ValueError(tr("review.nothing"))
    return dict(s)


def answered_for(meta: dict) -> tuple:
    """What an answer (a lookup's or a review action's) is about: the paper's identifiers, its entry and its review.
    Copied, so it can be compared with the paper read again when the answer arrives."""
    b = meta.get("bib") or {}
    return copy.deepcopy((paper_identity(meta), b.get("status"), _entry_text(b.get("raw") or ""), b.get("record"),
                          b.get("match"), b.get("review")))


_KEY = re.compile(r"^(\s*@\s*\w+\s*[{(])[^,]*,")


def _entry_text(raw: str) -> str:
    """The entry as written, without its citation key: a pasted entry has no record, so its text is its content,
    while a key renamed meanwhile (keys change only by rename_key) is not a change an answer is about."""
    return _KEY.sub(r"\1,", raw, count=1)


def _unchanged(asked: dict):
    """-> a check for the paper read again under its lock (lib.pending) when the answer arrives: an answer about a
    paper whose identifiers, entry or review changed meanwhile is dropped (a key renamed meanwhile stays)."""
    before = answered_for(asked)  # taken now: the action's own state may share parts of `asked`

    def check(meta: dict) -> dict:
        if answered_for(meta) != before:
            raise ValueError(tr("library.paperChanged"))
        return meta
    return check


def _client(client):
    from .service import _client as make
    return client or make()


async def check(lib: Library, cfg: dict, pid: str, client=None) -> dict:
    """"Check with <model>": ask whether the written entry is our paper. Below the threshold the entry stays, marked,
    and the list and revert are offered; couldn't ask is said as such."""
    pending = lib.pending(pid)
    meta = lib.get(pid)
    unchanged = _unchanged(meta)
    s = _state(meta)
    u = verifier(cfg)
    if u is None:
        raise ValueError(tr("review.off"))
    lib.check_writable()  # the answer is kept with the paper: don't spend a paid call if it can't be
    rec = (meta.get("bib") or {}).get("record") or {}
    if s.get("state") not in ("check", "doubted", "kept") or not rec:
        raise ValueError(tr("review.nothing"))
    cand = {"title": rec.get("title", ""), "authors": rec.get("authors") or [], "year": rec.get("year", ""),
            "venue": rec.get("venue_short") or rec.get("booktitle") or rec.get("journal") or "",
            "type": rec.get("type", ""), "doi": rec.get("doi", "")}
    own = client is None
    c = _client(client)
    try:
        p = await decisions.same_paper(u, s.get("ours") or {}, cand, c)
    except decisions.DecisionError as e:
        s["decision"] = _decision(u, "failed", error=e)
    else:
        ok = p >= u.threshold
        s.update(state="confirmed" if ok else "doubted", decision=_decision(u, "yes" if ok else "no", p))
    finally:
        if own:
            await c.aclose()
    with pending:
        return _save(lib, unchanged(lib.get(pid)), s)


def keep(lib: Library, pid: str) -> dict:
    """"Keep as is": the user's choice; the prompt goes away."""
    with lib.locked(pid):  # read, change and save as one step (sync handlers run side by side in the threadpool)
        meta = lib.get(pid)
        s = _state(meta)
        b = meta.get("bib") or {}
        if b.get("record"):  # what was kept: the entry in use (in a list, it may be none of the listed records)
            s["about"] = _entry_of_record(b["record"], b.get("status", ""), b.get("is_preprint"))
        s.update(state="kept", kept_at=_now())
        s.pop("newer", None)
        store(meta, s)
        meta = pin_choice(lib, meta)  # a later lookup keeps it, like a record the user picked
        return lib.save_meta(meta)


async def let_model_decide(lib: Library, cfg: dict, pid: str, client=None) -> dict:
    """"Let <model> decide" over the list. Its pick is written only if code checks pass and its probability clears
    the threshold; otherwise the list stays, with the probabilities it gave."""
    pending = lib.pending(pid)
    meta = lib.get(pid)
    unchanged = _unchanged(meta)
    s = _state(meta)
    u = verifier(cfg)
    if u is None:
        raise ValueError(tr("review.off"))
    if not offered(s.get("candidates") or []):
        raise ValueError(tr("review.nothingToOffer"))
    lib.check_writable()  # before the paid call
    own = client is None
    c = _client(client)
    try:
        r = Resolver(c)
        r.ours = s.get("ours") or {}
        res, s = await _choose(u, r, r.ours, s, c)
    finally:
        if own:
            await c.aclose()
    with pending:
        meta = unchanged(lib.get(pid))
        written = (meta.get("bib") or {}).get("record") or {}
        if res is not None and not (written.get("dblp_key") and written["dblp_key"] == res.record.get("dblp_key")):
            # the user asked for this pick: it is their choice, kept on later lookups (bib_store.pinned)
            m = dict(res.match or {})
            m.update(code_found_by=m.get("found_by") or "", found_by="user", chosen_by="model")  # at the user's request
            apply_resolved(lib, cfg, meta, replace(res, match=m))
        elif res is not None:  # the model chose the record already in use
            meta = pin_choice(lib, meta, (res.match or {}).get("verifier"))
        return _save(lib, meta, s)


async def use(lib: Library, cfg: dict, pid: str, key: str, client=None) -> dict:
    """The user takes a record from the list (the user decides: no model, the record fetched again from dblp)."""
    from .service import apply_dblp_key
    meta = lib.get(pid)
    s = _state(meta)
    if key not in {c.get("key") for c in s.get("candidates") or []}:
        raise ValueError(tr("review.notListed"))
    chosen = next(c for c in s["candidates"] if c.get("key") == key)
    s.update(state="picked", about={"key": key, "title": chosen.get("title", ""), "venue": chosen.get("venue", ""),
                                    "year": chosen.get("year", ""), "status": "dblp"},
             score=chosen.get("score"), authors=chosen.get("authors"), found_by=chosen.get("found_by", ""))
    s.pop("newer", None)
    return await apply_dblp_key(lib, cfg, pid, key, client, check=_unchanged(meta), after=lambda m: store(m, s))


def revert_target(meta: dict) -> str:
    """What "Revert" goes back to: the previous entry ("history"), else the paper's arXiv record ("arxiv"), else
    nothing ("")."""
    b = meta.get("bib") or {}
    if b.get("history"):
        return "history"
    if meta.get("arxiv_id") and b.get("status") != "arxiv":
        return "arxiv"
    return ""


async def revert(lib: Library, cfg: dict, pid: str, client=None) -> dict:
    """Go back from a doubted entry: to the previous entry itself, as it was kept in bib.history (its stored record
    rendered again in the house style; a pasted one pasted again), with no new lookup; else to the paper's arXiv
    record. The user's choice: kept on later lookups (bib_store.pinned)."""
    pending = lib.pending(pid)
    meta = lib.get(pid)
    unchanged = _unchanged(meta)
    s = _state(meta)
    target = revert_target(meta)
    if not target:
        raise ValueError(tr("review.noRevert"))
    chosen = {"found_by": "user", "at": time.time()}
    arxiv = None
    if target == "arxiv":
        own = client is None
        c = _client(client)
        try:
            aid = meta["arxiv_id"]
            arxiv = Resolved(await Resolver(c).arxiv_record(aid), "arxiv", f"https://arxiv.org/abs/{aid}", True,
                             match=chosen)
        finally:
            if own:
                await c.aclose()
    with pending:
        meta = unchanged(lib.get(pid))
        if arxiv is not None:
            meta = apply_resolved(lib, cfg, meta, arxiv)
        else:
            h = meta["bib"]["history"][-1]
            rec = h.get("record") or {}
            if h.get("status") == "manual" or not rec:
                meta = apply_paste(lib, cfg, meta, UserPaste(h.get("raw") or ""))
            else:
                meta = apply_resolved(lib, cfg, meta, Resolved(dict(rec), h.get("status") or "dblp",
                                                               h.get("source_url") or "", bool(h.get("is_preprint")),
                                                               match=chosen))
        s.update(state="choose" if s.get("candidates") else "kept", reverted_at=_now())
        s.pop("about", None)
        store(meta, s)
        return lib.save_meta(meta)

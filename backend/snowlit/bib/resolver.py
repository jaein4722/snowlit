"""Find the authoritative record for a paper and render it as BibTeX.

Order of trust:
  1. dblp (curated; the reference for CS / ML / vision venues), via its SPARQL service
  2. Crossref metadata for a DOI (publisher-registered) when dblp has no record
  3. dblp's CoRR record, then arXiv's own metadata, for genuine preprints

Records are structured fields from those sources; `render.render()` turns them
into BibTeX in one house style. No LLM anywhere in this path. A source that
cannot be reached is reported in `notes`, never treated as "not found".
"""
from __future__ import annotations

import difflib
import re
import time
from collections import Counter
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace

import httpx

from .bibtex import norm_title, strip_latex
from .dblp import Budget, Dblp, SourceUnavailable, is_corr, unreachable
from . import pacing
from .render import render
from ..i18n import Text, t as tr

def _ua() -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        v = version("snowlit")
    except PackageNotFoundError:
        v = "dev"
    return f"Snowlit/{v} (local paper reader; +https://github.com/jaein4722/snowlit)"


UA = _ua()  # names the program, never its user
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"

ARXIV_RE = re.compile(r"(?:arxiv[:/\s]*|abs/|pdf/)?(\d{4}\.\d{4,5})(v\d+)?", re.I)
OLD_ARXIV_RE = re.compile(r"(?:arxiv[:/\s]*|abs/|pdf/)([a-z\-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)


def _thesis_type(degree) -> str:
    """Crossref's free-text degree -> @phdthesis / @mastersthesis; "misc" when it doesn't say."""
    d = " ".join(degree or []).lower() if isinstance(degree, list) else str(degree or "").lower()
    if re.search(r"\b(ph\.? ?d|d\.? ?phil|doctor|doctorat|dr\.)", d):
        return "phdthesis"
    if re.search(r"\b(master|m\.? ?sc|m\.? ?phil|m\.?s|m\.?a)(?![a-z])", d):
        return "mastersthesis"
    return "misc"



def _why(e: Exception) -> object:
    """An exception's message, as the translatable text it was raised with when it was one."""
    return e.args[0] if e.args and isinstance(e.args[0], Text) else str(e)

@dataclass
class Resolved:
    record: dict
    status: str  # dblp | doi | arxiv
    source_url: str
    is_preprint: bool = False
    alternates: list = field(default_factory=list)  # other published versions (e.g. journal extension)
    match: dict | None = None  # how this record was found: code facts only (see Resolver.match_summary)

    @property
    def venue(self) -> str:
        return self.record.get("booktitle") or self.record.get("journal") or ""

    @property
    def bibtex(self) -> str:
        return render(self.record)


# ---------------- the published-version question (roadmap 5) ----------------
# Status of "is there a published version of this preprint?":
#   confirmed  a strong match on dblp (or a grey-zone one the optional verifier accepted, said so in its evidence:
#              kind dblp_verified, with the verifier and its probability), or a DOI the paper is linked to by an
#              identifier (arXiv's author-supplied DOI) whose Crossref record agrees on title (>= 0.93) and
#              first author
#              -- or, with the decision API on, a DOI candidate (below) whose record passed that same check and
#              that the decision model rates as the published version (evidence source "decision", kind verified)
#   candidate  evidence that doesn't settle it: a journal_ref or "accepted at ..." without a DOI, a DOI whose record
#              disagrees or couldn't be fetched, a Crossref relation on its own (Crossref relations are incomplete:
#              supporting evidence only, and their absence means nothing)
#   not_found  every source queried answered, and none knew a published version
#   failed     no evidence, and at least one source could not be asked ("couldn't ask" is never "not found")
PUBLISHED_STATUSES = ("confirmed", "candidate", "not_found", "failed")
# Words with which a source says a paper was accepted but not (yet) published: accepted manuscript, not the
# version of record.
ACCEPTED_RE = re.compile(r"\b(accepted|to appear|in press|forthcoming|camera[- ]ready)\b", re.I)
PUBLISHED_TYPES = {"journal-article", "proceedings-article", "book-chapter", "book", "monograph",
                   "reference-entry", "report"}


@dataclass(frozen=True)
class Evidence:
    """What one source said, and when. answer: found | none | failed."""
    source: str                 # dblp | arxiv | crossref
    answer: str
    at: float
    kind: str = ""              # dblp_match | dblp_verified | doi | journal_ref | comment | has-preprint |
    #                             is-preprint-of | record | verified (source "decision": the decision model's answer)
    doi: str = ""
    dblp_key: str = ""
    text: str = ""              # journal_ref / comment as the source wrote it
    stage: str = ""             # vor (version of record) | accepted (accepted manuscript) | ""
    checked: str = ""           # for a DOI: agrees | disagrees | unchecked (its record could not be fetched)
    verifier: str = ""          # a grey-zone match accepted by the decision API: which API / model ...
    p: float | None = None      # ... and its probability that it is the same paper (not a code match)
    error: object = None        # why a source could not be asked (a translatable message)

    def as_dict(self) -> dict:
        from ..i18n import stored
        d = {"source": self.source, "answer": self.answer, "at": self.at}
        for k in ("kind", "doi", "dblp_key", "text", "stage", "checked", "verifier"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        if self.p is not None:
            d["p"] = self.p
        if self.error is not None:
            d["lookup_error"] = stored(self.error)
        return d


@dataclass(frozen=True)
class PublishedCheck:
    """The answer to the published-version question, made only by Resolver.published_version()."""
    status: str
    stage: str                  # vor | accepted | "" (the sources don't say)
    target: dict | None         # what to switch to: dblp_key and/or doi, with title/venue/year for display
    evidence: tuple[Evidence, ...]
    checked_at: float

    def as_dict(self) -> dict:
        return {"status": self.status, "stage": self.stage, "target": self.target, "checked_at": self.checked_at,
                "sources": [e.as_dict() for e in self.evidence]}


def find_arxiv_id(s: str) -> str | None:
    m = ARXIV_RE.search(s) or OLD_ARXIV_RE.search(s)
    return m.group(1) if m else None


def find_doi(s: str) -> str | None:
    m = DOI_RE.search(s)
    if not m:
        return None
    return m.group(1).rstrip(".,;)]}")


def pretty(raw: str) -> str:
    """Put each top-level field on its own line. Whitespace-only change."""
    if raw.count("\n") >= 2:
        return raw.strip()
    head_end = raw.find(",")
    if head_end < 0:
        return raw
    out = [raw[: head_end + 1]]
    depth, cur, quote = 0, "", False
    body = raw[head_end + 1 :].rstrip()
    if body.endswith("}") or body.endswith(")"):
        body, tail = body[:-1], body[-1]
    else:
        tail = "}"
    for ch in body:
        if ch == '"' and depth == 0:
            quote = not quote
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "," and depth == 0 and not quote:
            if cur.strip():
                out.append("  " + cur.strip() + ",")
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append("  " + cur.strip())
    if out[-1].endswith(","):
        out[-1] = out[-1][:-1]
    out.append(tail)
    return "\n".join(out)


def title_match(a: str, b: str) -> float:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _surname(name: str) -> str:
    from .bibtex import _ascii
    name = name.strip()
    last = name.split(",")[0] if "," in name else (name.split()[-1] if name.split() else "")
    return re.sub(r"[^a-z]", "", _ascii(last).lower())


def _is_arxiv_doi(doi: str) -> bool:
    return doi.lower().startswith("10.48550/")


def _surnames(authors) -> list[str]:
    """Surnames of an author list given as a list of names or as one "A, B and C" string."""
    names = authors if isinstance(authors, (list, tuple)) else re.split(r",\s*|\s+and\s+", authors or "")
    return [s for s in (_surname(a) for a in names if a and a.strip()) if s]


def author_check(ours, theirs) -> str:
    """agrees | differs | unchecked. Agrees: their first author is one of our first two (a swap is allowed) and at
    least half of the shorter list is in common (a published version may add authors). Either list missing:
    unchecked, never agrees."""
    o, t = _surnames(ours), _surnames(theirs)
    if not o or not t:
        return "unchecked"
    common = sum((Counter(t) & Counter(o)).values())  # Kim, Kim, Lee: repeats count
    return "agrees" if t[0] in o[:2] and common >= max(1, (min(len(t), len(o)) + 1) // 2) else "differs"


def title_match_conflict(record: dict, *, authors="", doi: str = "", arxiv_id: str = "") -> str:
    """Whether a record found by its title alone may be taken for this paper (every source: dblp, Crossref, a .bib
    import). "" when it may; otherwise why not: "doi" (it has another DOI than one we already hold), "arxiv_id"
    (another arXiv id), "authors" (our authors are known and the record's differ or are missing). With no author
    list of ours the authors can't be compared and only the identifiers decide, as for a dblp pick."""
    base = lambda a: re.sub(r"v\d+$", "", (a or "").strip().lower())
    rec_doi = (record.get("doi") or "").strip().lower()
    if doi and rec_doi and rec_doi != doi.strip().lower() and not _is_arxiv_doi(rec_doi):
        return "doi"
    if arxiv_id and record.get("eprint") and base(record["eprint"]) != base(arxiv_id):
        return "arxiv_id"
    if _surnames(authors) and author_check(authors, record.get("authors") or []) != "agrees":
        return "authors"
    return ""


class Resolver:
    """`verify` (optional): async (ours: dict, hit: dict) -> P(same work). Used only for
    ambiguous title matches; anything below `verify_threshold` is left for manual review.
    `verify_published` (optional): async (ours, candidate) -> P(candidate is the published version of our
    preprint), asked by published_version() about a candidate code already found. Both are accept/veto signals
    only: a candidate that fails a code check (authors, identifiers, its record's title and first author) is
    never accepted, whatever they say."""

    def __init__(self, client: httpx.AsyncClient | None = None, verify=None, verify_threshold: float = 0.9,
                 verify_name: str = "", verify_published=None):
        self._client = client
        self._own = client is None
        self.verify = verify
        self.verify_published = verify_published
        self.verify_name = verify_name  # which decision API / model `verify` asks (kept with what it accepts)
        self.verify_threshold = verify_threshold
        self.candidate: dict | None = None  # ambiguous match the user should review
        self.notes: list[str] = []          # sources that could not be reached
        self.ours: dict = {}
        # every dblp record the last lookup looked at (see `_consider`), and whether code settled on exactly one
        self.considered: list[dict] = []
        self.settled: bool = False
        self._authors: dict[str, list[str]] = {}  # dblp author lists fetched during this lookup
        self._asked: dict[str, float] = {}         # verifier answers given during this lookup, by dblp key
        self._budget = Budget()                    # dblp queries left for this lookup (reset by each one)
        self._records: dict[str, dict] = {}        # dblp records fetched during this lookup

    async def __aenter__(self):
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": UA})
        return self

    async def __aexit__(self, *a):
        if self._own and self._client is not None:
            await self._client.aclose()

    @property
    def c(self) -> httpx.AsyncClient:
        assert self._client is not None
        return self._client

    @property
    def dblp(self) -> Dblp:
        return Dblp(self.c, self._budget)

    # ---------------- dblp matching ----------------
    @staticmethod
    def _informal(h: dict) -> bool:
        return bool(h.get("informal"))

    async def _same_authors(self, hits: list[dict]) -> list[dict]:
        """Keep hits whose author list agrees with ours: same first author, and at least half of the
        shorter list in common (published versions may add authors). Same-title papers by other
        people (think "Deep Learning") must never be picked on the title alone."""
        ours_list = [_surname(a) for a in re.split(r",\s*|\s+and\s+", self.ours.get("authors") or "") if a.strip()]
        ours_list = [a for a in ours_list if a]
        if not hits:
            return hits
        theirs = {k: [_surname(n) for n in v] for k, v in (await self._authors_of([h["key"] for h in hits])).items()}
        if ours_list:
            def agrees(h):
                t = theirs.get(h["key"]) or []
                if not t or t[0] not in ours_list[:2]:  # first author (allow a swap with the second)
                    return False
                common = sum((Counter(t) & Counter(ours_list)).values())  # Kim, Kim, Lee: repeats count
                return common >= max(1, (min(len(t), len(ours_list)) + 1) // 2)
            return [h for h in hits if agrees(h)]
        # no author list to compare: accept only if every tie has the same first author
        names = {(theirs.get(h["key"]) or [""])[0] for h in hits}
        return hits if len(names) == 1 else []

    async def _authors_of(self, keys: list[str]) -> dict[str, list[str]]:
        """dblp author lists, each record asked once per lookup (and none asked for nothing)."""
        missing = list(dict.fromkeys(k for k in keys if k not in self._authors))
        if missing:
            got = await self.dblp.authors_of(missing)
            for k in missing:
                self._authors[k] = got.get(k, [])
        return {k: self._authors[k] for k in keys if self._authors.get(k)}

    def _author_check(self, key: str) -> str:
        """agrees | differs | unchecked: the same rule as _same_authors, on author lists already fetched."""
        return author_check(self.ours.get("authors") or "", self._authors.get(key) or [])

    def _consider(self, title: str, hits: list[dict], taken: str = "", *, verified: dict | None = None) -> None:
        """The list of every dblp record this lookup looked at, for the user (how the entry was matched) and for
        whatever decides between several (the decision API layer). Code facts only: similarity, author check,
        how it was found, and why it was or wasn't taken. `settled`: code picked exactly one record by itself,
        with no other published record that could be it (title >= 0.75, authors not different). Without a verifier
        only the title search is asked, so `settled` can't see a version whose title changed."""
        by_key = {c["key"]: c for c in self.considered}
        for h in hits:
            s = round(title_match(title, h["title"]), 3)
            c = by_key.get(h["key"])
            if c is None:
                c = by_key[h["key"]] = {"key": h["key"], "title": h.get("title", ""), "venue": h.get("venue", ""),
                                        "year": h.get("year", ""), "type": h.get("type", ""),
                                        "preprint": bool(h.get("informal")), "found_by": h.get("via") or "title"}
            c.update({"score": s, "authors": self._author_check(h["key"])})
            if h["key"] in self._asked:  # the verifier's probability, whatever it decided
                c.update({"p": self._asked[h["key"]], "verified_by": self.verify_name or "verifier"})
        for c in by_key.values():
            p = c.get("p")
            if c["key"] == taken:
                c["why"] = "taken"
            elif c["authors"] == "differs":
                c["why"] = "authors"
            elif c["preprint"]:
                c["why"] = "preprint"
            elif c["score"] < 0.75:
                c["why"] = "title"
            elif c["score"] < 0.93:
                c["why"] = "rejected" if p is not None else "grey_zone"
            else:
                c["why"] = "alternate" if taken else "not_taken"
        # the taken record, then by similarity; other people's papers last
        self.considered = sorted(by_key.values(), key=lambda c: (c["why"] != "taken", c["why"] == "authors",
                                                                  -c["score"], c["year"] or "9999", c["key"]))[:12]
        rivals = [c for c in by_key.values() if c["key"] != taken and not c["preprint"] and c["score"] >= 0.75
                  and c["authors"] != "differs" and c["type"] != "proceedings"]
        self.settled = bool(taken) and not verified and not rivals

    def match_summary(self, found_by: str, record: dict) -> dict:
        """What is kept with the entry (bib.json `match`): how the kept record was found, its title similarity and
        author check, the verifier's answer if one was asked, and the other records considered."""
        key = record.get("dblp_key", "")
        mine = next((c for c in self.considered if key and c["key"] == key), None)
        title = self.ours.get("title") or ""
        out = {"found_by": (mine or {}).get("found_by") if found_by == "title" and mine else found_by,
               "score": mine["score"] if mine else (round(title_match(title, record.get("title", "")), 3)
                                                    if title else None),
               "authors": mine["authors"] if mine else "unchecked", "settled": self.settled if mine else None,
               "considered": [c for c in self.considered if c["key"] != key][:8], "at": time.time()}
        if getattr(self, "title_from", ""):  # which title the search used: the paper's own, or the stored one
            out["title_from"] = self.title_from
        if mine and mine.get("p") is not None:
            out["verifier"] = {"by": mine.get("verified_by", ""), "p": mine["p"]}
        return out

    async def _pick(self, title: str, hits: list[dict], *, allow_preprint: bool = True,
                    min_score: float = 0.93) -> tuple[dict, bool, list[dict]] | None:
        """Best hit -> (hit, is_preprint, other published versions). Thresholds are code, not AI."""
        pick = await self._pick_one(title, hits, allow_preprint=allow_preprint, min_score=min_score)
        self._consider(title, hits, pick[0]["key"] if pick else "",
                       verified=pick[0] if pick and pick[0].get("jev_p") is not None else None)
        return pick

    async def _pick_one(self, title: str, hits: list[dict], *, allow_preprint: bool = True,
                        min_score: float = 0.93) -> tuple[dict, bool, list[dict]] | None:
        scored = sorted(((title_match(title, h["title"]), h) for h in hits), key=lambda x: -x[0])
        strong = [(s, h) for s, h in scored if s >= min_score]
        if strong:
            kept = await self._same_authors([h for _, h in strong][:20])
            if not kept and self.candidate is None:
                self.candidate = {**strong[0][1], "score": round(strong[0][0], 3), "reason": "author_mismatch"}
            strong = [(s, h) for s, h in strong if h in kept]
        published = [h for s, h in strong if not self._informal(h) and h.get("type") != "proceedings"]
        if published:
            # same score: the conference version first (journal extensions come later)
            published.sort(key=lambda h: (-title_match(title, h["title"]), h.get("type") != "inproceedings",
                                          h.get("year") or "9999"))
            return published[0], False, published[1:]
        # no strong published record. A published version whose title changed is a grey-zone record, also when
        # the preprint itself (dblp's CoRR copy) matched strongly: when a preprint won't do (the published-version
        # check) or a verifier can decide, those records are looked at too. Without a verifier, a lookup that may
        # end at the preprint works as before (the owner's choice).
        if not strong or not allow_preprint or self.verify is not None:
            got = await self._grey(title, [(s, h) for s, h in scored if 0.75 <= s < min_score
                                           and not (strong and self._informal(h))], allow_preprint)
            if got:
                return got
        if strong and allow_preprint:
            return strong[0][1], True, []
        return None

    async def _grey(self, title: str, grey: list, allow_preprint: bool) -> tuple[dict, bool, list[dict]] | None:
        """Grey-zone hits (title 0.75-0.93): only a verifier may accept one, and never one whose authors differ
        or can't be compared; any other is left as the candidate for the user."""
        # looking for a preprint's published version: ask that question rather than "same work"
        ask = self.verify_published if (not allow_preprint and self.verify_published) else self.verify
        if ask is not None and grey and self.ours.get("authors"):
            try:
                await self._authors_of([h["key"] for _, h in grey[:6]])
            except SourceUnavailable as e:  # couldn't check: the user decides, not the verifier
                self.notes.append(_why(e))
                if self.candidate is None:
                    self.candidate = {**grey[0][1], "score": round(grey[0][0], 3)}
                grey = []
        if ask is not None:
            # an author list that differs is a failed code check: no verifier may accept that record, so it isn't
            # asked (it stays for the user)
            differs = [(s, h) for s, h in grey if self._author_check(h["key"]) == "differs"]
            if differs and self.candidate is None:
                self.candidate = {**differs[0][1], "score": round(differs[0][0], 3), "reason": "author_mismatch"}
            grey = [(s, h) for s, h in grey if (s, h) not in differs]
        for s, h in grey[:2]:
            if ask is not None and self._author_check(h["key"]) != "agrees":
                # no author list to compare (ours, e.g. a PDF without one, or dblp's): the author check can't be
                # made, so no decision model may accept the match; it goes to the user
                if self.candidate is None:
                    self.candidate = {**h, "score": round(s, 3)}
                continue
            if ask is not None:
                try:
                    theirs = self._authors.get(h["key"])  # shown to the verifier when code fetched them
                    p = await ask(self.ours or {"title": title},
                                  {**h, "authors": ", ".join(theirs)} if theirs else h)
                except Exception as e:  # couldn't ask: say so and leave the match to the user
                    note = tr("jev.verifyFailed", error=e)
                    if note not in self.notes:
                        self.notes.append(note)
                    if self.candidate is None:
                        self.candidate = {**h, "score": round(s, 3)}
                    continue
                h = {**h, "jev_p": round(p, 3), "verified_by": self.verify_name or "verifier"}
                self._asked[h["key"]] = h["jev_p"]
                if p >= self.verify_threshold and (allow_preprint or not self._informal(h)):
                    return h, self._informal(h), []
            if self.candidate is None:
                self.candidate = {**h, "score": round(s, 3)}
        return None

    async def _search(self, title: str) -> list[dict]:
        """Exact title first; then every word; then a looser prefix search, each only if needed. With a verifier
        configured, also the records by the same authors (`_by_authors`), so a published version whose title
        changed is seen too; without one, no extra request is made (the owner's choice)."""
        hits = await self.dblp.search(title, exact=True)
        if not hits:
            hits = await self.dblp.search(title)
        if not any(title_match(title, h["title"]) >= 0.93 for h in hits):
            seen = {h["key"] for h in hits}
            hits += [h for h in await self.dblp.search(title, loose=True) if h["key"] not in seen]
        if self.verify is not None:
            seen = {h["key"] for h in hits}
            hits += [h for h in await self._by_authors(title, hits) if h["key"] not in seen]
        return hits

    async def _by_authors(self, title: str, hits: list[dict]) -> list[dict]:
        """Records by this paper's authors, found from its own dblp CoRR record (dblp's person ids): a title hit
        with our authors, else the record carrying our arXiv DOI. None when dblp has no such record."""
        anchor = None
        strong = [h for h in hits if title_match(title, h["title"]) >= 0.93][:20]
        own = [h for h in strong if is_corr(h["key"])][:5]
        if own and self.ours.get("authors"):
            await self._authors_of([h["key"] for h in strong])  # one query, also what _pick checks next
            anchor = next((h for h in own if self._author_check(h["key"]) == "agrees"), None)
        if anchor is None and self.ours.get("arxiv_id"):
            base = re.sub(r"v\d+$", "", self.ours["arxiv_id"].strip())
            key = next((k for k in await self.dblp.by_doi(f"10.48550/arXiv.{base}") if is_corr(k)), None)
            if key:
                anchor = {"key": key}
                for h in hits:
                    if h["key"] == key:
                        h["via"] = "arxiv_id"
        if anchor is None:
            return []
        found = await self.dblp.by_same_authors(anchor["key"])
        # author lists only for records whose title could make them a match (below 0.75 they never are)
        await self._authors_of([h["key"] for h in found if title_match(title, h["title"]) >= 0.75][:20])
        return found

    def _agrees(self, res: Resolved, doi: str, arxiv_id: str) -> bool:
        """Roadmap 3: a record found by title must not contradict the paper's own identifiers. A different DOI
        (the paper is another version or another work) or a CoRR record of another arXiv id is not taken; it
        is left as a candidate for the user, and the paper's own DOI record is used when there is one."""
        # the authors were compared when the hit was picked (_same_authors); here only the identifiers
        why = title_match_conflict(res.record, doi=doi, arxiv_id=arxiv_id)
        if not why:
            return True
        self.notes.append(self._conflict_note(why, res.record, doi, arxiv_id))
        if self.candidate is None:
            r = res.record
            self.candidate = {"key": r.get("dblp_key", ""), "title": r.get("title", ""), "year": r.get("year", ""),
                              "venue": r.get("venue_short", ""), "type": r.get("type", ""), "reason": "id_mismatch"}
        return False

    @staticmethod
    def _conflict_note(why: str, record: dict, doi: str, arxiv_id: str) -> Text:
        if why == "doi":
            return tr("bib.doiMismatch", ours=doi, theirs=record.get("doi", ""))
        if why == "arxiv_id":
            return tr("bib.arxivMismatch", ours=arxiv_id, theirs=record.get("eprint", ""))
        return tr("bib.authorsMismatch", theirs=", ".join((record.get("authors") or [])[:3]) or "?")

    async def _dblp_resolved(self, key: str, pre: bool, alternates=()) -> Resolved:
        if key not in self._records:  # a record looked at twice in one lookup is asked once
            self._records[key] = await self.dblp.record(key)
        rec = dict(self._records[key])
        pre = bool(rec.get("informal"))  # the record's own classification wins over the caller's guess
        return Resolved(rec, "dblp", f"https://dblp.org/rec/{key}", pre,
                        [{k: a.get(k) for k in ("key", "title", "venue", "year", "type")} for a in alternates])

    # ---------------- Crossref ----------------
    async def crossref_work(self, doi: str) -> dict:
        """Crossref's message for a DOI, as Crossref gives it."""
        await pacing.CROSSREF.wait()
        try:
            r = await self.c.get(f"https://api.crossref.org/works/{doi}")
        except httpx.HTTPError as e:
            raise unreachable("Crossref", e)
        if r.status_code == 404:
            raise LookupError(tr("source.noDoi", doi=doi))
        if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
            raise SourceUnavailable(tr("source.badStatus", source="Crossref", status=r.status_code))
        try:
            return r.json().get("message", {})
        except ValueError:
            raise SourceUnavailable(tr("source.unparsable", source="Crossref"))

    async def crossref_record(self, doi: str, work: dict | None = None) -> dict:
        m = work if work is not None else await self.crossref_work(doi)
        strip = lambda s: re.sub(r"<[^>]+>", "", re.sub(r"\s+", " ", s or "")).strip()
        # theses carry their date as "approved" and often an empty "issued" ([[None]])
        year = next((str(d["date-parts"][0][0]) for d in (m.get(k) or {} for k in
                     ("published-print", "published-online", "issued", "approved"))
                     if (d.get("date-parts") or [[None]])[0][0]), "")
        people = m.get("author") or []
        authors = [" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "") for a in people]
        ctype = {"proceedings-article": "inproceedings", "journal-article": "article",
                 "book-chapter": "incollection", "book": "book", "posted-content": "misc",
                 "dissertation": _thesis_type(m.get("degree"))}.get(m.get("type", ""), "misc")
        container = strip((m.get("container-title") or [""])[0])
        rec = {"type": ctype, "title": strip((m.get("title") or [""])[0]), "authors": [a for a in authors if a],
               "year": year, "pages": m.get("page", ""), "volume": m.get("volume", ""),
               "number": m.get("issue", ""), "publisher": m.get("publisher", ""), "doi": m.get("DOI", doi),
               "url": f"https://doi.org/{m.get('DOI', doi)}", "source": "crossref"}
        if people and all(a.get("family") for a in people):  # Crossref splits names: kept for "Last, First"
            rec["authors_split"] = [{"given": a.get("given", ""), "family": a["family"]} for a in people]
        if ctype in ("inproceedings", "incollection"):
            rec["booktitle"] = container
        elif ctype == "article":
            rec["journal"] = container
        if m.get("type") == "dissertation":
            school = strip(((m.get("institution") or [{}])[0]).get("name", ""))
            rec.pop("publisher")  # a thesis names its school; the DOI registrant (a library agency) is not it
            if ctype == "misc":  # degree not stated: say "thesis" without guessing PhD or master's
                rec["howpublished"] = ", ".join(x for x in ("Thesis", school) if x)
            else:
                rec["school"] = school
        return rec

    async def crossref_title_doi(self, title: str) -> str | None:
        await pacing.CROSSREF.wait()
        try:
            r = await self.c.get("https://api.crossref.org/works",
                                 params={"query.bibliographic": strip_latex(title), "rows": 3})
        except httpx.HTTPError as e:
            raise unreachable("Crossref", e)
        if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
            raise SourceUnavailable(tr("source.badStatus", source="Crossref", status=r.status_code))
        try:
            items = r.json().get("message", {}).get("items", [])
        except ValueError:
            raise SourceUnavailable(tr("source.unparsable", source="Crossref"))
        for it in items:
            t = (it.get("title") or [""])[0]
            if title_match(title, t) >= 0.95:
                return it.get("DOI")
        return None

    # ---------------- arXiv ----------------
    async def _arxiv_entries(self, ids: list[str]) -> list[ET.Element]:
        """One arXiv API request (paced: arXiv asks for one every 3 s) for one or several ids."""
        await pacing.ARXIV.wait()
        try:
            r = await self.c.get("https://export.arxiv.org/api/query",
                                 params={"id_list": ",".join(ids)} | ({"max_results": len(ids)} if len(ids) > 10 else {}))
        except httpx.HTTPError as e:
            raise unreachable("arXiv", e)
        if r.status_code != 200:
            raise SourceUnavailable(tr("source.badStatus", source="arXiv", status=r.status_code))
        try:
            root = ET.fromstring(r.text)
        except ET.ParseError:
            raise SourceUnavailable(tr("source.unparsable", source="arXiv"))
        return [e for e in root.findall(f"{ATOM}entry") if e.find(f"{ATOM}title") is not None]

    @staticmethod
    def _arxiv_parse(e: ET.Element, arxiv_id: str) -> dict:
        g = lambda tag: re.sub(r"\s+", " ", (e.findtext(f"{ATOM}{tag}") or "")).strip()
        authors = [re.sub(r"\s+", " ", a.findtext(f"{ATOM}name") or "").strip() for a in e.findall(f"{ATOM}author")]
        doi = e.findtext(f"{ARXIV_NS}doi") or ""
        prim = e.find(f"{ARXIV_NS}primary_category")
        ax = lambda tag: re.sub(r"\s+", " ", e.findtext(f"{ARXIV_NS}{tag}") or "").strip()
        return {"title": g("title"), "abstract": g("summary"), "authors": authors,
                "year": g("published")[:4], "arxiv_id": arxiv_id, "doi": doi.strip(),
                "primary_class": prim.get("term", "") if prim is not None else "",
                # written by the authors, not checked by arXiv: evidence for the published version, never data
                "journal_ref": ax("journal_ref"), "comment": ax("comment")}

    async def arxiv_meta(self, arxiv_id: str) -> dict:
        entries = await self._arxiv_entries([arxiv_id])
        if not entries:
            raise ValueError(f"arXiv id not found: {arxiv_id}")
        return self._arxiv_parse(entries[0], arxiv_id)

    async def arxiv_meta_many(self, ids: list[str]) -> dict[str, dict]:
        """Several papers in as few requests as arXiv allows (ARXIV_BATCH ids each). Ids arXiv doesn't know are
        left out. Raises SourceUnavailable when arXiv can't be asked."""
        base = lambda a: re.sub(r"v\d+$", "", (a or "").strip().lower())
        out: dict[str, dict] = {}
        ids = list(dict.fromkeys(i for i in ids if i))
        for n in range(0, len(ids), pacing.ARXIV_BATCH):
            chunk = ids[n:n + pacing.ARXIV_BATCH]
            wanted = {base(i): i for i in chunk}
            for e in await self._arxiv_entries(chunk):
                m = re.search(r"abs/(.+)$", (e.findtext(f"{ATOM}id") or "").strip())
                own = wanted.get(base(m.group(1))) if m else None
                if own:
                    out[own] = self._arxiv_parse(e, own)
        return out

    async def arxiv_record(self, arxiv_id: str, meta: dict | None = None) -> dict:
        meta = meta or await self.arxiv_meta(arxiv_id)
        return {"type": "misc", "title": meta["title"], "authors": meta["authors"], "year": meta["year"],
                "eprint": arxiv_id, "primaryclass": meta.get("primary_class", ""),
                "url": f"https://arxiv.org/abs/{arxiv_id}", "source": "arxiv"}

    # ---------------- orchestration ----------------
    async def resolve(self, *, title: str = "", doi: str = "", arxiv_id: str = "",
                      authors: list[str] | None = None, year: str = "", arxiv: dict | None = None,
                      title_from: str = "") -> Resolved | None:
        """dblp published (by DOI, then title) -> Crossref (DOI) -> dblp CoRR -> arXiv. `arxiv`: arXiv's metadata
        for arxiv_id when the caller already has it; `title_from`: where `title` came from (kept with the match)."""
        self.ours = {"title": title, "authors": ", ".join(authors or []), "year": year,
                     "doi": doi, "arxiv_id": arxiv_id}
        self.title_from = title_from if title else ""
        self.notes, self.candidate = [], None
        self.considered, self.settled, self._authors, self._asked = [], False, {}, {}
        self._budget, self._records = Budget(), {}
        arx_meta: dict | None = arxiv or None
        if not title and arxiv_id:
            self.title_from = "arxiv"
            try:
                arx_meta = arx_meta or await self.arxiv_meta(arxiv_id)
                title = self.ours["title"] = arx_meta["title"]
                # the author list tells same-title papers apart (and is what a verifier is shown)
                self.ours["authors"] = self.ours["authors"] or ", ".join(arx_meta["authors"])
                self.ours["year"] = self.ours["year"] or arx_meta["year"]
            except (SourceUnavailable, ValueError) as e:
                self.notes.append(_why(e))
        pub_doi = doi if doi and not _is_arxiv_doi(doi) else ""
        pick = None
        try:
            if pub_doi:
                for k in await self.dblp.by_doi(pub_doi):
                    res = await self._dblp_resolved(k, False)
                    if not res.is_preprint:
                        return self._done(res, "doi")
            if title:
                pick = await self._pick(title, await self._search(title))
                if pick and not pick[1]:
                    res = await self._dblp_resolved(pick[0]["key"], False, pick[2])
                    if self._agrees(res, pub_doi, arxiv_id):
                        return self._done(res, "title")
                    self._rejected(pick[0]["key"])
                    pick = None
        except (SourceUnavailable, LookupError) as e:
            self.notes.append(_why(e))
        if pub_doi:
            try:
                return self._done(Resolved(await self.crossref_record(pub_doi), "doi", f"https://doi.org/{pub_doi}"),
                                  "doi")
            except (SourceUnavailable, LookupError) as e:
                self.notes.append(_why(e))
        if title and not arxiv_id and not pick:
            try:
                d = await self.crossref_title_doi(title)
                if d:
                    rec = await self.crossref_record(d)
                    why = title_match_conflict(rec, authors=self.ours["authors"], doi=pub_doi, arxiv_id=arxiv_id)
                    if not why:
                        return self._done(Resolved(rec, "doi", f"https://doi.org/{d}"), "crossref_title")
                    self.notes.append(self._conflict_note(why, rec, pub_doi, arxiv_id))
            except (SourceUnavailable, LookupError) as e:  # couldn't ask is not "not found": say why
                self.notes.append(_why(e))
        if pick:
            try:
                res = await self._dblp_resolved(pick[0]["key"], True)
                if self._agrees(res, pub_doi, arxiv_id):
                    return self._done(res, "title")
                self._rejected(pick[0]["key"])
            except (SourceUnavailable, LookupError) as e:
                self.notes.append(_why(e))
        if arxiv_id:
            try:
                return self._done(Resolved(await self.arxiv_record(arxiv_id, arx_meta), "arxiv",
                                           f"https://arxiv.org/abs/{arxiv_id}", True), "arxiv_id")
            except (SourceUnavailable, ValueError) as e:
                self.notes.append(_why(e))
        return None

    def _done(self, res: Resolved, found_by: str) -> Resolved:
        """Attach how the record was found (bib.json `match`); a record code didn't pick from the list is not settled."""
        if res.record.get("dblp_key") not in {c["key"] for c in self.considered}:
            self.settled = False
        return replace(res, match=self.match_summary(found_by, res.record))

    def _rejected(self, key: str) -> None:
        """A title match that contradicts the paper's own identifiers (see _agrees)."""
        for c in self.considered:
            if c["key"] == key:
                c["why"] = "id_mismatch"
        self.settled = False

    async def published_version(self, *, title: str, arxiv_id: str = "", doi: str = "",
                                authors: list[str] | None = None, arxiv: dict | None = None,
                                arxiv_error: object = None) -> PublishedCheck:
        """Ask dblp, arXiv and Crossref whether this preprint has a published version (roadmap 5). Code only:
        identifiers, title similarity and author lists decide; nothing is written here."""
        self.ours = {"title": title, "authors": ", ".join(authors or []), "doi": doi, "arxiv_id": arxiv_id}
        self.notes, self.candidate = [], None
        self.considered, self.settled, self._authors, self._asked = [], False, {}, {}
        self._budget, self._records = Budget(), {}
        now = time.time
        ev: list[Evidence] = []
        dblp_hit = dblp_cand = None
        self._mismatch = ""
        if title:
            try:
                n = len(self.notes)
                dblp_hit = await self.find_published(title)
                failed = self.notes[n:]  # an author list or the verifier that couldn't be asked
                if dblp_hit:
                    dblp_hit, failed = await self._published_ids_agree(dblp_hit, doi, arxiv_id, failed)
                    if dblp_hit is None and self._mismatch:
                        ev.append(Evidence("dblp", "none", now(), "id_mismatch", dblp_key=self._mismatch))
                if dblp_hit and dblp_hit.get("jev_p") is not None:  # accepted by the verifier, not by the code
                    ev.append(Evidence("dblp", "found", now(), "dblp_verified", dblp_key=dblp_hit["key"], stage="vor",
                                       verifier=dblp_hit.get("verified_by", ""), p=dblp_hit["jev_p"]))
                elif dblp_hit:
                    ev.append(Evidence("dblp", "found", now(), "dblp_match", dblp_key=dblp_hit["key"], stage="vor"))
                else:
                    # a grey-zone record nobody settled (no verifier, the verifier said no or couldn't be asked, its
                    # authors couldn't be fetched) stays a candidate for the user; a record code rejected does not
                    c = self.candidate
                    if c and c.get("key") and c.get("reason") not in ("author_mismatch", "id_mismatch") \
                            and not self._informal(c):
                        dblp_cand = c
                        ev.append(Evidence("dblp", "found", now(), "dblp_candidate", dblp_key=c["key"]))
                    ev += [Evidence("dblp", "failed", now(), error=e) for e in failed]
                    if not dblp_cand and not failed and not any(e.source == "dblp" for e in ev):
                        ev.append(Evidence("dblp", "none", now()))
            except (SourceUnavailable, LookupError) as e:
                ev.append(Evidence("dblp", "failed", now(), error=_why(e)))
        arx: dict = {}
        if arxiv_id:
            try:
                # `arxiv`: this paper's entry from a batch request (check every preprint at once); {} = arXiv
                # answered without it; `arxiv_error`: the batch request could not be made
                if arxiv_error is not None:
                    raise SourceUnavailable(arxiv_error)
                if arxiv is not None and not arxiv:
                    raise ValueError(arxiv_id)
                arx = arxiv or await self.arxiv_meta(arxiv_id)
                found = []
                if arx.get("doi") and not _is_arxiv_doi(arx["doi"]):
                    found.append(Evidence("arxiv", "found", now(), "doi", doi=arx["doi"], stage="vor"))
                if arx.get("journal_ref"):
                    found.append(Evidence("arxiv", "found", now(), "journal_ref", text=arx["journal_ref"],
                                          stage="accepted" if ACCEPTED_RE.search(arx["journal_ref"]) else ""))
                if arx.get("comment") and ACCEPTED_RE.search(arx["comment"]):
                    found.append(Evidence("arxiv", "found", now(), "comment", text=arx["comment"][:300],
                                          stage="accepted"))
                ev += found or [Evidence("arxiv", "none", now())]
            except SourceUnavailable as e:
                ev.append(Evidence("arxiv", "failed", now(), error=_why(e)))
            except ValueError:  # arXiv doesn't know the id: it answered
                ev.append(Evidence("arxiv", "none", now()))
        if arxiv_id or (doi and not _is_arxiv_doi(doi)):
            try:
                ev += await self._crossref_relations(arxiv_id, doi)
            except (SourceUnavailable, LookupError) as e:
                ev.append(Evidence("crossref", "failed", now(), error=_why(e)))
        # every DOI a source linked to this paper is checked against its own Crossref record (at most three)
        works: dict[str, dict | None] = {}
        for e in ev:
            if e.doi and e.doi.lower() not in works and len(works) < 3:
                try:
                    works[e.doi.lower()] = await self.crossref_work(e.doi)
                except (SourceUnavailable, LookupError):
                    works[e.doi.lower()] = None
        ev = [replace(e, checked=self._doi_agrees(works.get(e.doi.lower()), title, arxiv_id)) if e.doi else e
              for e in ev]
        check = self._published_status(ev, dblp_hit, works, dblp_cand)
        return await self._verify_candidate(check, works)

    async def _verify_candidate(self, check: PublishedCheck, works: dict) -> PublishedCheck:
        """With the decision API on: a candidate found by DOI (e.g. a Crossref relation) whose record passed the
        code check (title and first author) may be confirmed by a high probability that it is the published
        version; a low one, or no answer, leaves it a candidate. The answer is kept as evidence only."""
        tg = check.target or {}
        if self.verify_published is None or check.status != "candidate" or not tg.get("doi") \
                or tg.get("checked") != "agrees":
            return check
        # the authors' own DOI (arXiv) names another work: identifiers disagree, so no decision model may confirm
        if any(e.source == "arxiv" and e.kind == "doi" and e.doi.lower() != tg["doi"].lower() for e in check.evidence):
            return check
        w = works.get(tg["doi"].lower()) or {}
        people = w.get("author") or []
        cand = {"title": tg.get("title", ""), "venue": tg.get("venue", ""), "year": tg.get("year", ""),
                "doi": tg["doi"], "type": w.get("type", ""),
                "authors": [" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "")
                            for a in people]}
        name = self.verify_name or "verifier"
        try:
            p = round(float(await self.verify_published(self.ours, cand)), 3)
        except Exception as e:  # couldn't ask: it stays a candidate, and the evidence says why
            ev = Evidence("decision", "failed", time.time(), "verified", doi=tg["doi"], verifier=name,
                          error=tr("jev.verifyFailed", error=e))
            return replace(check, evidence=check.evidence + (ev,))
        accepted = p >= self.verify_threshold
        ev = Evidence("decision", "found" if accepted else "none", time.time(), "verified", doi=tg["doi"],
                      verifier=name, p=p)
        target = {**tg, "jev_p": p, "verified_by": name}
        return replace(check, status="confirmed" if accepted else "candidate", target=target,
                       stage=check.stage or ("vor" if accepted else ""), evidence=check.evidence + (ev,))

    async def _published_ids_agree(self, hit: dict, doi: str, arxiv_id: str, failed: list):
        """A published record found by title (code or verifier) must not contradict the paper's own DOI: no verifier
        overrides an identifier mismatch. Its record is fetched only when the paper has a DOI of its own. Returns
        (hit or None, failures); a record that can't be fetched leaves the hit a candidate, not a confirmation."""
        pub_doi = doi if doi and not _is_arxiv_doi(doi) else ""
        if not pub_doi:
            return hit, failed
        try:
            rec = (await self._dblp_resolved(hit["key"], False)).record
        except (SourceUnavailable, LookupError) as e:
            self.candidate = {**hit, "score": round(title_match(self.ours.get("title") or "", hit["title"]), 3)}
            return None, failed + [_why(e)]
        if title_match_conflict(rec, doi=pub_doi, arxiv_id=arxiv_id):
            self._mismatch = hit["key"]
            self.candidate = {**hit, "reason": "id_mismatch"}
            return None, failed
        return hit, failed

    async def _crossref_relations(self, arxiv_id: str, doi: str) -> list[Evidence]:
        """Crossref's relations: published works that say `has-preprint` this arXiv paper (DataCite DOI
        10.48550/arXiv.<id>), and, for a preprint with its own Crossref DOI, its `is-preprint-of` links."""
        now = time.time
        out = []
        if arxiv_id:
            base = re.sub(r"v\d+$", "", arxiv_id)
            await pacing.CROSSREF.wait()
            try:
                r = await self.c.get("https://api.crossref.org/works", params={
                    "filter": f"relation.object:10.48550/arXiv.{base},relation.object:10.48550/arxiv.{base}",
                    "rows": 5, "select": "DOI,title,type,relation"})
            except httpx.HTTPError as e:
                raise unreachable("Crossref", e)
            if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
                raise SourceUnavailable(tr("source.badStatus", source="Crossref", status=r.status_code))
            try:
                items = r.json().get("message", {}).get("items", [])
            except ValueError:
                raise SourceUnavailable(tr("source.unparsable", source="Crossref"))
            target = f"10.48550/arxiv.{base}".lower()
            for it in items:
                rel = it.get("relation") or {}
                for kind, stage in (("has-preprint", "vor"), ("has-manuscript", "accepted")):
                    if any(re.sub(r"v\d+$", "", (x.get("id") or "").lower()) == target for x in rel.get(kind) or []):
                        if it.get("type") in PUBLISHED_TYPES and it.get("DOI"):
                            out.append(Evidence("crossref", "found", now(), kind, doi=it["DOI"], stage=stage))
        if doi and not _is_arxiv_doi(doi):
            try:
                m = await self.crossref_work(doi)
            except LookupError:  # the DOI isn't Crossref's (e.g. DataCite): an answer, not a failure
                m = {}
            for kind, stage in (("is-preprint-of", "vor"), ("is-manuscript-of", "accepted")):
                for x in (m.get("relation") or {}).get(kind) or []:
                    if x.get("id-type") == "doi" and x.get("id"):
                        out.append(Evidence("crossref", "found", now(), kind, doi=x["id"], stage=stage))
        return out or [Evidence("crossref", "none", now())]

    def _doi_agrees(self, work: dict | None, title: str, arxiv_id: str) -> str:
        """agrees: the DOI's record is a published work with this paper's title (>= 0.93) and first author."""
        if work is None:
            return "unchecked"
        if work.get("type") not in PUBLISHED_TYPES:
            return "disagrees"  # e.g. another preprint (posted-content)
        theirs = re.sub(r"<[^>]+>", "", (work.get("title") or [""])[0])
        if title_match(title, theirs) < 0.93:
            return "disagrees"
        ours = _surnames(self.ours.get("authors") or "")
        if not ours:  # nothing to compare the first author with: not checked, never "agrees"
            return "unchecked"
        first = next((_surname(a.get("family") or a.get("name") or "") for a in work.get("author") or []
                      if a.get("sequence") == "first"), "") or \
            next((_surname(a.get("family") or a.get("name") or "") for a in work.get("author") or []), "")
        if ours and first and first not in ours[:2]:
            return "disagrees"
        if ours and not first:
            return "disagrees"
        return "agrees"

    @staticmethod
    def _published_status(ev: list[Evidence], dblp_hit: dict | None, works: dict,
                          dblp_cand: dict | None = None) -> PublishedCheck:
        found = [e for e in ev if e.answer == "found"]
        # identifier links that passed the code check; a Crossref relation alone is supporting evidence only
        linked = [e for e in found if e.doi and e.checked == "agrees" and e.source == "arxiv"]
        supported = [e for e in found if e.doi and e.checked == "agrees"]
        if dblp_hit or linked:
            status = "confirmed"
        elif found:
            status = "candidate"
        elif any(e.answer == "failed" for e in ev):
            status = "failed"
        else:
            status = "not_found"
        target = None
        if dblp_hit:
            # no DOI next to it: nothing checks that a DOI found elsewhere is this dblp record's (a journal extension)
            target = {k: dblp_hit.get(k) for k in ("title", "venue", "year", "type", "jev_p", "verified_by")
                      if dblp_hit.get(k) is not None} | {"dblp_key": dblp_hit["key"]}
        elif dblp_cand and not supported:
            # a close dblp title nobody settled: the user checks it (accepting it fetches the record again)
            target = {k: dblp_cand.get(k) for k in ("title", "venue", "year", "type", "score")
                      if dblp_cand.get(k) is not None} | {"dblp_key": dblp_cand["key"]}
        else:
            pick = (linked or supported or [e for e in found if e.doi])[:1]
            if pick:
                w = works.get(pick[0].doi.lower()) or {}
                strip = lambda x: re.sub(r"<[^>]+>", "", re.sub(r"\s+", " ", x or "")).strip()
                year = next((str(d["date-parts"][0][0]) for d in (w.get(k) or {} for k in
                             ("published-print", "published-online", "issued")) if (d.get("date-parts") or [[None]])[0][0]), "")
                target = {"doi": pick[0].doi, "title": strip((w.get("title") or [""])[0]),
                          "venue": strip((w.get("container-title") or [""])[0]), "year": year,
                          "checked": pick[0].checked}
        stages = {e.stage for e in found if e.stage and e.checked != "disagrees"}
        # a published record (dblp, or a DOI that passed the check) is the version of record; otherwise the
        # sources may say "accepted"; otherwise they don't say
        stage = "vor" if (dblp_hit or supported) else ("accepted" if "accepted" in stages else
                                                         ("vor" if "vor" in stages else ""))
        return PublishedCheck(status, stage, target, tuple(ev), time.time())

    async def find_published(self, title: str) -> dict | None:
        """For a preprint: is there a published (non-CoRR) version on dblp?
        Raises SourceUnavailable when dblp can't be asked (that is not "no")."""
        pick = await self._pick(title, await self._search(title), allow_preprint=False)
        return pick[0] if pick else None

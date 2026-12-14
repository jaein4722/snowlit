"""DBLP through its public SPARQL query service (https://sparql.dblp.org).

dblp.org's search API and `.bib` record pages now answer programs with an
anti-bot challenge page; the SPARQL service is dblp's documented interface for
programmatic queries (blog.dblp.org, 2024-09-09: public service, rate limited,
"don't overload"). Snowlit sends about three small queries per paper, paced (bib/pacing.py).

Everything here is deterministic retrieval. Matching thresholds stay in the
resolver; a response that is not HTTP 200 + SPARQL JSON is "unavailable", which
callers must keep apart from "not found".
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

import httpx

from ..i18n import t as tr
from . import pacing

ENDPOINT = "https://sparql.dblp.org/sparql"
REC = "https://dblp.org/rec/"
PREFIX = ("PREFIX dblp: <https://dblp.org/rdf/schema#>\n"
          "PREFIX ql: <http://qlever.cs.uni-freiburg.de/builtin-functions/>\n")
BIBTEX_TYPE = "http://purl.org/net/nknouf/ns/bibtex#"
TIMEOUT = 10.0  # seconds for one query: a lookup moves on ("couldn't ask") instead of hanging on one record
_HOMONYM = re.compile(r"\s+\d{4}$")  # dblp disambiguation suffix: "Qian Wang 0001"
_STOP = {"with", "from", "into", "over", "under", "using", "towards", "toward", "via", "their", "your", "that",
         "this", "what", "when", "where", "which", "while", "about", "through", "beyond", "without"}


class SourceUnavailable(RuntimeError):
    """A bibliographic source could not be queried (network, challenge page, bad response)."""


def unreachable(source: str, e: httpx.HTTPError) -> SourceUnavailable:
    """A request to `source` that failed on the way: a timeout says so; other errors keep their class name."""
    if isinstance(e, httpx.TimeoutException):
        return SourceUnavailable(tr("source.timeout", source=source))
    return SourceUnavailable(tr("source.connectFailed", source=source, error=type(e).__name__))


KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-./]{2,200}$")


def is_corr(key: str) -> bool:
    return key.startswith("journals/corr/")


def _preprint(key: str, informal_type: str, venue: str) -> bool:
    """dblp's own classification decides. Some early ICLR papers live under journals/corr/ keys yet are
    typed Inproceedings with venue ICLR, so the key prefix alone is not enough."""
    return bool(informal_type) or (is_corr(key) and venue in ("", "CoRR"))


def check_key(key: str) -> str:
    if not KEY_RE.match(key or "") or ".." in key:
        raise ValueError(tr("dblp.badKey", key=repr(key)))
    return key


def _lit(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _val(b: dict, k: str) -> str:
    return (b.get(k) or {}).get("value", "")


def _iri_doi(doi: str) -> str:
    return "https://doi.org/" + quote(doi.strip(), safe="/.:;()-_")


class Budget:
    """How many dblp queries one lookup may still send (pacing.DBLP_PER_LOOKUP)."""
    def __init__(self, n: int | None = None):
        self.n = pacing.DBLP_PER_LOOKUP if n is None else n
        self.left = self.n


class Dblp:
    def __init__(self, client: httpx.AsyncClient, budget: Budget | None = None):
        self.c = client
        self.budget = budget

    async def query(self, sparql: str) -> list[dict]:
        """One SPARQL query: paced (pacing.DBLP, shared by the whole process), within the lookup's budget, and
        given up after TIMEOUT seconds. Every failure is SourceUnavailable: "couldn't ask", never "not found"."""
        if self.budget is not None:
            if self.budget.left <= 0:
                raise SourceUnavailable(tr("dblp.tooMany", n=self.budget.n))
            self.budget.left -= 1
        await pacing.DBLP.wait()
        try:
            r = await self.c.get(ENDPOINT, params={"query": PREFIX + sparql},
                                 headers={"Accept": "application/sparql-results+json"}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise unreachable("DBLP", e)
        ctype = r.headers.get("content-type", "")
        if r.status_code != 200 or "json" not in ctype:
            raise SourceUnavailable(tr("source.badStatusType", source="DBLP", status=r.status_code, type=ctype.split(";")[0] or tr("source.noType")))
        try:
            return r.json()["results"]["bindings"]
        except Exception:
            raise SourceUnavailable(tr("source.unparsable", source="DBLP"))

    async def search(self, title: str, limit: int = 300, loose: bool = False, exact: bool = False) -> list[dict]:
        """Records whose title contains every word of `title` (dblp's text index).
        exact=True: only titles equal to `title` ignoring case and a final period (finds "Deep Learning"
        even when thousands of titles contain those words). loose=True: only the distinctive words, as
        prefixes ("videos" -> "vide*"), so near-identical titles still come back for scoring."""
        title = unicodedata.normalize("NFKC", title)  # ligatures (ﬂ) would split words
        toks = re.findall(r"[a-z0-9]+", title.lower())
        if loose:
            # the three most distinctive words only, so one misquoted word in a citation still finds it
            toks = sorted({t for t in toks if len(t) >= 4 and t not in _STOP}, key=len, reverse=True)[:3]
            words = " ".join(t[:max(4, len(t) - 2)] + "*" for t in toks)
        else:
            words = " ".join(w for w in toks if len(w) >= 2)
        if not words:
            return []
        t = _lit(re.sub(r"\s+", " ", title.strip().lower()).rstrip("."))
        flt = f'FILTER(LCASE(STR(?title)) IN ("{t}", "{t}.")) ' if exact else ""
        rows = await self.query(
            f'SELECT ?publ ?title ?type ?year ?venue ?informal WHERE {{ ?publ dblp:title ?title . '
            f'?text ql:contains-entity ?title . ?text ql:contains-word "{words}" . {flt}'
            f'OPTIONAL {{ ?publ dblp:bibtexType ?type }} OPTIONAL {{ ?publ dblp:yearOfPublication ?year }} '
            f'OPTIONAL {{ ?publ dblp:publishedIn ?venue }} '
            f'OPTIONAL {{ ?publ a ?informal . FILTER(?informal = dblp:Informal) }} }} LIMIT {int(limit)}')
        out: dict[str, dict] = {}
        for b in rows:
            key = _val(b, "publ").removeprefix(REC)
            if key and key not in out:
                out[key] = {"key": key, "title": _val(b, "title").rstrip("."), "year": _val(b, "year"),
                            "venue": _val(b, "venue"), "type": _val(b, "type").removeprefix(BIBTEX_TYPE).lower(),
                            "informal": _preprint(key, _val(b, "informal"), _val(b, "venue"))}
        return list(out.values())

    async def authors_of(self, keys: list[str]) -> dict[str, list[str]]:
        """Ordered author names for several records in one query, to tell same-title papers apart."""
        keys = [check_key(k) for k in keys]
        if not keys:
            return {}
        values = " ".join(f"<{REC}{k}>" for k in keys)
        rows = await self.query(f"SELECT ?publ ?ord ?name WHERE {{ VALUES ?publ {{ {values} }} "
                                f"?publ dblp:hasSignature ?s . ?s dblp:signatureOrdinal ?ord ; dblp:signatureDblpName ?name }}")
        by: dict[str, dict[int, str]] = {}
        for b in rows:
            try:
                by.setdefault(_val(b, "publ").removeprefix(REC), {}).setdefault(
                    int(_val(b, "ord")), _HOMONYM.sub("", _val(b, "name")).strip())
            except ValueError:
                continue
        return {k: [v[i] for i in sorted(v)] for k, v in by.items()}

    async def by_same_authors(self, key: str, limit: int = 40) -> list[dict]:
        """Records by the authors of record `key` (dblp's person ids, so homonyms don't mix): the same first author
        and at least half of the list (two at least when there are two or more), published in the record's year or later. This finds a published version
        whose title changed ("Wasserstein GAN" -> "Wasserstein Generative Adversarial Networks"), which a title
        search cannot. Same shape as search(); most shared authors first, then the earliest."""
        iri = f"<{REC}{check_key(key)}>"
        rows = await self.query(
            f"SELECT ?publ ?title ?type ?year ?venue ?informal (COUNT(DISTINCT ?a) AS ?shared) WHERE {{ "
            f"{iri} dblp:yearOfPublication ?y0 ; dblp:numberOfCreators ?n ; dblp:hasSignature ?s0 . "
            f"?s0 dblp:signatureOrdinal 1 ; dblp:signatureCreator ?first . {iri} dblp:authoredBy ?a . "
            f"?publ dblp:authoredBy ?first , ?a ; dblp:title ?title ; dblp:yearOfPublication ?year . "
            f"FILTER(STR(?year) >= STR(?y0)) "
            f"OPTIONAL {{ ?publ dblp:bibtexType ?type }} OPTIONAL {{ ?publ dblp:publishedIn ?venue }} "
            f"OPTIONAL {{ ?publ a ?informal . FILTER(?informal = dblp:Informal) }} }} "
            f"GROUP BY ?publ ?title ?type ?year ?venue ?informal ?n "
            f"HAVING (COUNT(DISTINCT ?a) >= IF(?n < 2, 1, IF(?n < 4, 2, ?n - FLOOR(?n / 2)))) ORDER BY DESC(?shared) ?year ?publ LIMIT {int(limit)}")
        out: dict[str, dict] = {}
        for b in rows:
            k = _val(b, "publ").removeprefix(REC)
            if k and k != key and k not in out:
                out[k] = {"key": k, "title": _val(b, "title").rstrip("."), "year": _val(b, "year"),
                          "venue": _val(b, "venue"), "type": _val(b, "type").removeprefix(BIBTEX_TYPE).lower(),
                          "informal": _preprint(k, _val(b, "informal"), _val(b, "venue")), "via": "authors"}
        return list(out.values())

    async def by_doi(self, doi: str) -> list[str]:
        """dblp keys of records carrying this DOI (dblp keeps the DOI's original case)."""
        d = doi.strip()
        variants = list(dict.fromkeys([d, d.upper(), d.lower()]))  # fixed order: same query text every time
        values = " ".join(f"<{_iri_doi(d)}>" for d in variants)
        rows = await self.query(f"SELECT DISTINCT ?publ WHERE {{ VALUES ?doi {{ {values} }} ?publ dblp:doi ?doi }}")
        return [_val(b, "publ").removeprefix(REC) for b in rows if _val(b, "publ").startswith(REC)]

    async def record(self, key: str) -> dict:
        """Structured record for one dblp key: what Snowlit renders BibTeX from. One query: the record's fields,
        its authors, its proceedings' editors and its venue series are four UNION branches (rows of one kind each,
        so nothing multiplies). The key is written into every branch: dblp's engine answers that in well under a
        second, where VALUES shared by the branches took seconds."""
        i = f"<{REC}{check_key(key)}>"
        allrows = await self.query(
            f"SELECT * WHERE {{ {{ {i} dblp:title ?title . "
            f"OPTIONAL {{ {i} dblp:bibtexType ?type }} OPTIONAL {{ {i} dblp:yearOfPublication ?year }} "
            f"OPTIONAL {{ {i} dblp:pagination ?pages }} OPTIONAL {{ {i} dblp:publishedIn ?venue }} "
            f"OPTIONAL {{ {i} dblp:publishedInJournal ?journal }} "
            f"OPTIONAL {{ {i} dblp:publishedInJournalVolume ?volume }} "
            f"OPTIONAL {{ {i} dblp:publishedInJournalVolumeIssue ?issue }} "
            f"OPTIONAL {{ {i} dblp:doi ?doi }} OPTIONAL {{ {i} dblp:primaryDocumentPage ?ee }} "
            f"OPTIONAL {{ {i} dblp:publishedBy ?pub }} "
            f"OPTIONAL {{ {i} a ?informal . FILTER(?informal = dblp:Informal) }} "
            f"OPTIONAL {{ {i} dblp:publishedAsPartOf ?proc . OPTIONAL {{ ?proc dblp:title ?procTitle }} "
            f"OPTIONAL {{ ?proc dblp:publishedBy ?procPub }} OPTIONAL {{ ?proc dblp:publishedInSeries ?series }} "
            f"OPTIONAL {{ ?proc dblp:publishedInSeriesVolume ?seriesVol }} OPTIONAL {{ ?proc dblp:isbn ?isbn }} }} }} "
            f"UNION {{ {i} dblp:hasSignature ?s . ?s dblp:signatureOrdinal ?ord ; dblp:signatureDblpName ?name }} "
            f"UNION {{ {i} dblp:publishedAsPartOf ?eproc . ?eproc dblp:hasSignature ?es . "
            f"?es dblp:signatureOrdinal ?eord ; dblp:signatureDblpName ?ename }} "
            f"UNION {{ {i} dblp:publishedInStream ?st . OPTIONAL {{ ?st dblp:primaryStreamTitle ?stitle }} "
            f"OPTIONAL {{ ?st dblp:formerStreamTitle ?former }} OPTIONAL {{ ?st dblp:iso4 ?iso }} }} }}")
        rows = [b for b in allrows if _val(b, "title")]
        arows = [{"ord": b["ord"], "name": b["name"]} for b in allrows if _val(b, "ord")]
        erows = [{"ord": b["eord"], "name": b["ename"]} for b in allrows if _val(b, "eord")]
        series = _series([b for b in allrows if _val(b, "st")], "stitle")
        if not rows:
            raise LookupError(tr("dblp.noRecord", key=key))
        first = lambda k: next((_val(b, k) for b in rows if _val(b, k)), "")
        def ordered(bindings) -> list[str]:
            seen: dict[int, str] = {}
            for b in bindings:
                try:
                    seen.setdefault(int(_val(b, "ord")), _HOMONYM.sub("", _val(b, "name")).strip())
                except ValueError:
                    continue
            return [seen[i] for i in sorted(seen)]
        btype = first("type").removeprefix(BIBTEX_TYPE).lower() or "misc"
        rec = {
            "type": btype, "title": first("title").rstrip("."),
            "authors": ordered(arows), "year": first("year"),
            "pages": first("pages"), "volume": first("volume"), "number": first("issue"),
            "doi": first("doi").removeprefix("https://doi.org/"), "url": first("ee"),
            "publisher": first("procPub") or first("pub"), "venue_short": first("venue"),
            "dblp_key": key, "source": "dblp", "informal": _preprint(key, first("informal"), first("venue")),
        }
        if btype in ("inproceedings", "incollection"):
            rec["booktitle"] = (first("procTitle") or first("venue")).rstrip(".")
            if first("series"):  # e.g. ECCV in Lecture Notes in Computer Science, volume 8691
                rec["series"] = first("series")
                rec["volume"] = rec["volume"] or first("seriesVol")
            rec["editors"] = ordered(erows)
            isbn = sorted({_val(b, "isbn").removeprefix("urn:isbn:") for b in rows if _val(b, "isbn")})
            if isbn:
                rec["isbn"] = isbn[0]
        elif btype == "article":
            rec["journal"] = first("journal") or first("venue")
        if is_corr(key):
            m = re.search(r"abs/([\w.\-/]+)", rec["volume"])
            if m:
                rec["eprint"] = m.group(1)
        if series:
            rec["venue_series"] = series
        return rec


def _series(rows: list[dict], title_var: str) -> dict | None:
    """The venue series (dblp "stream") a record belongs to, as dblp names it: id, current title (with the acronym in
    parentheses), former titles and, for journals, the ISO 4 abbreviation. Used only to render the venue in another
    style; a record without one is rendered as before."""
    by: dict[str, dict] = {}
    for b in rows:
        sid = _val(b, "st").removeprefix("https://dblp.org/streams/")
        if not sid:
            continue
        s = by.setdefault(sid, {"id": sid, "title": "", "former": [], "iso4": ""})
        s["title"] = s["title"] or _val(b, title_var)
        s["iso4"] = s["iso4"] or _val(b, "iso")
        if _val(b, "former") and _val(b, "former") not in s["former"]:
            s["former"].append(_val(b, "former"))
    # a paper in LNCS belongs to its conference and to the book series: the venue is the conference
    picks = sorted(by.values(), key=lambda s: (s["id"].startswith("series/"), s["id"]))
    return picks[0] if picks and picks[0]["title"] else None

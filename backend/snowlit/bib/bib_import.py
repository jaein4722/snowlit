"""Read a .bib file the user already cites from, and match its entries to the library (roadmap 14).

Code only, no network and no writes here: service.py asks the sources (through the resolver, paced) and
bib_store.apply_import() writes. Every `@` block of the file becomes a row of the preview, an unreadable one
too; nothing is dropped silently.

What the file says is kept byte for byte (`Block.raw`). For matching, field values are read with @string
macros expanded and fields inherited through `crossref` filled in (`Block.fields`). An entry stored as pasted
gets a self-contained copy (`Block.standalone`): macros replaced by their text, inherited fields written in,
the `crossref` field dropped, everything else unchanged (docs/CITATION_ENGINE.md, ".bib import").
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .bibtex import norm_title, parse_entry, strip_latex
from .resolver import author_check, title_match

# BibTeX's predefined month macros: kept as written (every style knows them)
MONTHS = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"}
_HEAD = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")
_KEY = re.compile(r"\s*([^,\s{}()=\"#%]+)\s*,")
_FIELD = re.compile(r"\s*([A-Za-z][A-Za-z0-9_\-:.]*)\s*=\s*")
_BARE = re.compile(r"[A-Za-z0-9_\-:.+/']+")
# @string expansion is eager (a definition uses the values defined before it), so it can't recurse; but
# `@string{a = a # a}` repeated doubles the text each time. One value may be at most MAX_VALUE characters, and a
# file may add through macros and crossref at most ten times its own length (at least EXPAND_BUDGET);
# beyond that the entry is reported unreadable.
MAX_VALUE = 100_000
EXPAND_BUDGET = 2_000_000


@dataclass
class Value:
    text: str                 # the value with macros expanded and outer delimiters removed
    start: int                # span of the value expression in the entry's raw text
    end: int
    macro: bool = False       # uses an @string macro or # concatenation (not self-contained)
    undefined: list[str] = field(default_factory=list)
    too_long: bool = False    # expanding its macros went past MAX_VALUE / EXPAND_BUDGET (text is cut short)


@dataclass
class Block:
    """One `@...` block of the file, in order."""
    index: int
    type: str                 # lower-case entry type ("article"), or "" for a block that couldn't be read
    key: str = ""
    raw: str = ""             # exactly as written in the file
    fields: dict[str, str] = field(default_factory=dict)  # expanded, crossref filled in (for matching)
    own: dict[str, Value] = field(default_factory=dict)   # the entry's own fields with their spans
    error: str = ""           # why it couldn't be read: unbalanced | no_key | no_fields | too_long
    undefined: list[str] = field(default_factory=list)    # @string names used but never defined
    crossref_parent: bool = False                          # another entry names this one in `crossref`
    crossref_missing: bool = False                         # its `crossref` names an entry the file doesn't have
    standalone: str = ""      # self-contained text to store as pasted

    @property
    def ident(self) -> dict[str, str]:
        """The fields identifiers (DOI, arXiv id) are read from: the entry's own. Inherited ones name the parent
        (`journal = {CoRR}, volume = {abs/...}` on a proceedings would make every child that arXiv paper)."""
        return {k: v.text for k, v in self.own.items()}


@dataclass
class BibFile:
    blocks: list[Block]
    strings: dict[str, str]
    preambles: int = 0
    comments: int = 0

    @property
    def entries(self) -> list[Block]:
        return [b for b in self.blocks if b.type]


def _match_close(s: str, i: int, opener: str) -> int:
    """Index just past the delimiter closing s[i-1] == opener, or -1 when the file ends first."""
    closer = "}" if opener == "{" else ")"
    depth, n = 1, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "{" or (opener == "(" and c == "("):
            depth += 1
        elif c == "}" or (opener == "(" and c == ")"):
            depth -= 1
            if depth == 0:
                return i + 1 if c == closer or opener == "{" else -1
        i += 1
    return -1


class _Expansion:
    """What macro expansion may still add in this file, and the @string names whose value was too long."""
    def __init__(self, size: int = 0) -> None:
        self.budget = max(EXPAND_BUDGET, 10 * size)
        self.too_long: set[str] = set()
        self.undefined: dict[str, list[str]] = {}  # @string name -> names its own definition used undefined


def _value(s: str, i: int, strings: dict[str, str], exp: _Expansion | None = None) -> tuple[Value, int]:
    """Read `"a" # macro # {b}` starting at s[i]; returns the value and the index after it."""
    exp = exp or _Expansion()
    n = len(s)
    start = i
    parts: list[str] = []
    size = 0
    macro, undefined, too_long = False, [], False
    while i < n:
        c = s[i]
        if c == "{":
            j = _match_close(s, i + 1, "{")
            if j < 0:
                j = n
            parts.append(s[i + 1:j - 1])
            size += len(parts[-1])
            i = j
        elif c == '"':
            depth, j = 0, i + 1
            while j < n:
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                elif s[j] == '"' and depth == 0:
                    break
                j += 1
            parts.append(s[i + 1:j])
            size += len(parts[-1])
            i = j + 1
        else:
            m = _BARE.match(s, i)
            if not m:
                break
            word = m.group(0)
            if word.isdigit():
                parts.append(word)
            elif word.lower() in exp.too_long:
                macro = too_long = True
            elif word.lower() in strings:
                text = strings[word.lower()]
                macro = True
                if too_long or size + len(text) > MAX_VALUE or len(text) > exp.budget:
                    too_long = True
                else:
                    parts.append(text)
                    size += len(text)
                    exp.budget -= len(text)
                undefined.extend(exp.undefined.get(word.lower(), []))
            elif word.lower() in MONTHS:
                parts.append(word)
            else:
                parts.append(word)
                macro = True
                undefined.append(word)
            i = m.end()
        end = i
        while i < n and s[i].isspace():
            i += 1
        if i < n and s[i] == "#":
            macro = True
            i += 1
            while i < n and s[i].isspace():
                i += 1
            continue
        return Value("".join(parts), start, end, macro, undefined, too_long), i
    return Value("".join(parts), start, i, macro, undefined, too_long), i


def _fields(body: str, i: int, end: int, strings: dict[str, str], exp: _Expansion | None = None) -> dict[str, Value]:
    out: dict[str, Value] = {}
    while i < end:
        m = _FIELD.match(body, i)
        if not m:
            break
        v, i = _value(body, m.end(), strings, exp)
        out[m.group(1).lower()] = v
        while i < end and body[i] in " \t\r\n,":
            i += 1
    return out


def _commented(text: str, at: int) -> bool:
    """`% @article{...}` on a commented-out line (biber and most editors treat % as a comment)."""
    line_start = text.rfind("\n", 0, at) + 1
    return text[line_start:at].lstrip().startswith("%")


def parse_file(text: str) -> BibFile:
    """Every block of the file, in order. @string definitions are applied to the entries after them (as BibTeX
    does); @comment and @preamble blocks are counted, not imported."""
    strings: dict[str, str] = {}
    exp = _Expansion(len(text))
    blocks: list[Block] = []
    preambles = comments = 0
    pos = 0
    while True:
        m = _HEAD.search(text, pos)
        if not m:
            break
        if _commented(text, m.start()):
            pos = m.end()
            continue
        etype, opener = m.group(1).lower(), m.group(2)
        end = _match_close(text, m.end(), opener)
        if etype == "comment":
            comments += 1
            pos = end if end > 0 else m.end()
            continue
        if end < 0:
            nxt = re.compile(r"^\s*@", re.M).search(text, m.end())
            stop = nxt.start() if nxt else len(text)
            blocks.append(Block(len(blocks), "", raw=text[m.start():stop].strip(), error="unbalanced"))
            pos = stop
            continue
        raw = text[m.start():end]
        pos = end
        body_end = len(raw) - 1
        if etype == "preamble":
            preambles += 1
            continue
        if etype == "string":
            for name, v in _fields(raw, m.end() - m.start(), body_end, strings, exp).items():
                if v.too_long:
                    strings.pop(name, None)
                    exp.too_long.add(name)
                else:
                    strings[name] = v.text
                    exp.too_long.discard(name)
                exp.undefined[name] = v.undefined
            continue
        km = _KEY.match(raw, m.end() - m.start())
        if not km:
            blocks.append(Block(len(blocks), "", raw=raw.strip(), error="no_key"))
            continue
        own = _fields(raw, km.end(), body_end, strings, exp)
        if not own:
            blocks.append(Block(len(blocks), "", key=km.group(1), raw=raw.strip(), error="no_fields"))
            continue
        if any(v.too_long for v in own.values()):
            blocks.append(Block(len(blocks), "", key=km.group(1), raw=raw.strip(), error="too_long"))
            continue
        undefined = sorted({u for v in own.values() for u in v.undefined})
        blocks.append(Block(len(blocks), etype, km.group(1), raw.strip(), {k: v.text for k, v in own.items()},
                            own, undefined=undefined))
    _crossrefs(blocks, exp)
    for b in blocks:
        if b.type:
            b.standalone = _standalone(b)
    return BibFile(blocks, strings, preambles, comments)


# What a child may take from its `crossref` parent: fields that describe the container (the proceedings or the
# book). Identifiers (doi, url, eprint, isbn …) name the parent itself, and the parent's own author, title,
# pages or abstract are not the child's: a child given the volume's DOI would be looked up and matched as the
# volume.
CONTAINER_FIELDS = {"booktitle", "booksubtitle", "booktitleaddon", "maintitle", "mainsubtitle", "publisher",
                    "editor", "editora", "editorb", "editorc", "editortype", "year", "month", "date", "address",
                    "location", "organization", "institution", "school", "series", "volume", "volumes", "number",
                    "edition", "eventtitle", "eventdate", "venue", "journal", "journaltitle", "language"}


def _crossrefs(blocks: list[Block], exp: _Expansion | None = None) -> None:
    """Fields a child inherits from the entry its `crossref` names: BibTeX's rule (only fields the child lacks;
    a parent's `title` becomes the child's `booktitle`), limited to fields that describe the container
    (CONTAINER_FIELDS). Inherited text counts against the file's expansion budget: a child that would go past it
    is unreadable (too_long)."""
    exp = exp or _Expansion()
    by_key = {b.key.lower(): b for b in blocks if b.type}
    for b in blocks:
        parent = by_key.get(b.fields.get("crossref", "").strip().lower()) if b.type else None
        if b.type and "crossref" in b.own and not parent:
            b.crossref_missing = True  # the stored copy drops the field anyway: the user is told
        if not parent or parent is b:
            continue
        parent.crossref_parent = True
        add: dict[str, str] = {}
        for k, v in parent.fields.items():
            k = "booktitle" if k == "title" else k
            if k in CONTAINER_FIELDS and k not in b.fields:
                add.setdefault(k, v)
        cost = sum(len(v) for v in add.values())
        if cost > exp.budget:
            b.type, b.error, b.fields, b.own = "", "too_long", {}, {}
            continue
        exp.budget -= cost
        b.fields.update(add)


def _standalone(b: Block) -> str:
    """The entry as written, made self-contained: macro values replaced by their text in braces, inherited
    fields added, the crossref field removed. A self-contained entry is returned unchanged."""
    raw = b.raw
    inherited = {k: v for k, v in b.fields.items() if k not in b.own and k != "crossref"} if "crossref" in b.own else {}
    edits = [(v.start, v.end, "{" + v.text + "}") for v in b.own.values() if v.macro and not v.undefined]
    if "crossref" in b.own:
        v = b.own["crossref"]
        # from the comma before the field to the end of its value (the comma after it then ends the field before)
        edits.append((raw.rfind(",", 0, v.start), v.end, ""))
    if not edits and not inherited:
        return raw
    out = raw
    for s, e, new in sorted(edits, key=lambda x: -x[0]):
        out = out[:s] + new + out[e:]
    if inherited:
        close = out.rstrip()
        body, tail = close[:-1].rstrip(), close[-1]
        add = "".join(f",\n  {k} = {{{v}}}" for k, v in inherited.items())
        out = (body.rstrip(",") + add + "\n" + tail)
    # the result must still read back as one entry with the same key; otherwise keep it as written
    e = parse_entry(out)
    return out if e and e.key == b.key else raw


# ---------------- identifiers ----------------
_NEW_ID = r"\d{4}\.\d{4,5}"
_OLD_ID = r"[a-z\-]+(?:\.[A-Z]{2})?/\d{7}"
_ARXIV_ONLY = re.compile(rf"^\s*(?:arxiv:\s*)?({_NEW_ID}|{_OLD_ID})(?:v\d+)?\s*$", re.I)
# arXiv named right before the id: an arxiv.org link, "arXiv:2304.02643", "arXiv preprint arXiv:...", arXiv's DOI
_ARXIV_SAID = re.compile(rf"(?:arxiv\.org/(?:abs|pdf)/|arxiv(?:\s+preprint)?\s*(?:arxiv)?\s*[:\s]\s*|"
                         rf"10\.48550/arxiv\.)({_NEW_ID}|{_OLD_ID})", re.I)
_DOI = re.compile(r"(10\.\d{4,9}/[^\s\"<>{}]+)", re.I)


def arxiv_id(f: dict[str, str]) -> str:
    """The entry's arXiv id, only where a field says arXiv (never a number pattern found anywhere: an ACM DOI
    like 10.1145/3292500.3330701 holds one). Without its version."""
    prefix = (f.get("archiveprefix") or f.get("eprinttype") or "").strip().lower()
    ep = f.get("eprint", "")
    m = _ARXIV_ONLY.match(ep)
    if m and (prefix == "arxiv" or not prefix):
        return m.group(1)
    if re.match(r"^\s*(corr|arxiv)", f.get("journal", ""), re.I):  # dblp: journal = {CoRR}, volume = {abs/...}
        m = re.match(rf"^\s*abs/({_NEW_ID}|{_OLD_ID})", f.get("volume", ""))
        if m:
            return m.group(1)
    for k in ("url", "doi", "journal", "howpublished", "note", "booktitle", "eprint"):
        m = _ARXIV_SAID.search(strip_latex(f.get(k, "")) if k != "url" else f.get(k, ""))
        if m:
            return m.group(1)
    return ""


def doi(f: dict[str, str]) -> str:
    """The entry's DOI (doi field, or a doi.org link), lower-cased; arXiv's own DOIs are left out (see arxiv_id)."""
    for k in ("doi", "url"):
        v = f.get(k, "")
        if k == "url" and "doi.org/" not in v.lower():
            continue
        m = _DOI.search(v.replace("\\_", "_"))
        if m:
            d = m.group(1).rstrip(".,;)]}").lower()
            if not d.startswith("10.48550/"):
                return d
    return ""


def authors(f: dict[str, str]) -> list[str]:
    """"Last, First and ..." -> ["First Last", ...] (the form the resolver compares)."""
    out = []
    for a in re.split(r"\s+and\s+", f.get("author", "").strip()):
        a = strip_latex(a).strip()
        if not a or a.lower() == "others":
            continue
        if "," in a:
            last, first = a.split(",", 1)
            a = f"{first.strip()} {last.strip()}".strip()
        out.append(a)
    return out


def year(f: dict[str, str]) -> str:
    m = re.search(r"\d{4}", f.get("year", "") or f.get("date", ""))
    return m.group(0) if m else ""


# ---------------- the library ----------------
@dataclass
class LibIndex:
    """The library's papers by identifier, key and normalised title, built once per preview / apply."""
    papers: dict[str, dict]
    by_doi: dict[str, str]
    by_arxiv: dict[str, str]
    by_dblp: dict[str, str]
    by_key: dict[str, str]
    by_norm: dict[str, list[str]]
    trashed_keys: dict[str, dict] = field(default_factory=dict)  # keys of papers in the trash (still reserved)

    @classmethod
    def build(cls, papers: list[dict], trashed: list[dict] = ()) -> "LibIndex":
        idx = cls({}, {}, {}, {}, {}, {})
        for p in trashed:
            if (p.get("bib") or {}).get("key"):
                idx.trashed_keys.setdefault(p["bib"]["key"], p)
        for p in papers:
            pid = p["id"]
            idx.papers[pid] = p
            b = p.get("bib") or {}
            rec = b.get("record") or {}
            for d in (p.get("doi"), rec.get("doi")):
                if d:
                    idx.by_doi.setdefault(d.lower(), pid)
            for a in [p.get("arxiv_id"), rec.get("eprint")] + [(v.get("record") or {}).get("eprint")
                                                              for v in b.get("versions") or []]:
                if a:
                    idx.by_arxiv.setdefault(_base(a), pid)
            if rec.get("dblp_key"):
                idx.by_dblp.setdefault(rec["dblp_key"], pid)
            if b.get("key"):
                idx.by_key.setdefault(b["key"], pid)
            n = norm_title(p.get("title", ""))
            if n:
                idx.by_norm.setdefault(n, []).append(pid)
        return idx

    def by_title(self, title: str, names: list[str]) -> tuple[str, float] | None:
        """Best library paper by title: (pid, score) with score >= 0.75; a strong match (>= 0.93) also needs the
        first author to agree when both sides name authors."""
        n = norm_title(title)
        if len(n) < 8:
            return None
        best: tuple[str, float] | None = None
        for pid in self.by_norm.get(n, []):
            best = (pid, 1.0)
            break
        if best is None:
            import difflib
            for other, pids in self.by_norm.items():
                if not (0.75 <= min(len(n), len(other)) / max(len(n), len(other))):
                    continue
                sm = difflib.SequenceMatcher(None, n, other)
                if sm.real_quick_ratio() < 0.75 or sm.quick_ratio() < 0.75:
                    continue
                s = sm.ratio()
                if s >= 0.75 and (best is None or s > best[1]):
                    best = (pids[0], s)
        if best and best[1] >= 0.93 and author_check(names, self.papers[best[0]].get("authors") or []) == "differs":
            return best[0], min(best[1], 0.92)  # same title, other people: never a strong match
        return best


def _base(a: str) -> str:
    return re.sub(r"v\d+$", "", (a or "").strip().lower())


def library_match(idx: LibIndex, f: dict[str, str], ident: dict[str, str] | None = None
                  ) -> tuple[str, str, float] | None:
    """(pid, matched_by, score) for the paper this entry already is in the library: DOI, arXiv id, then title.
    Identifiers come from `ident` when given (Block.ident: the entry's own fields), else from `f`."""
    ids = f if ident is None else ident
    d, a = doi(ids), arxiv_id(ids)
    if d and d in idx.by_doi:
        return idx.by_doi[d], "doi", 1.0
    if a and _base(a) in idx.by_arxiv:
        return idx.by_arxiv[_base(a)], "arxiv", 1.0
    hit = idx.by_title(f.get("title", ""), authors(f))
    if not hit:
        return None
    pid, score = hit
    p = idx.papers[pid]
    theirs_doi = (p.get("doi") or ((p.get("bib") or {}).get("record") or {}).get("doi") or "").lower()
    if d and theirs_doi and d != theirs_doi:
        score = min(score, 0.92)  # another version or another work with the same title: the user decides
    return pid, "title", score


def record_match(idx: LibIndex, rec: dict) -> str | None:
    """The library paper a fetched record already is (same DOI, dblp record or arXiv id)."""
    if rec.get("doi") and rec["doi"].lower() in idx.by_doi:
        return idx.by_doi[rec["doi"].lower()]
    if rec.get("dblp_key") and rec["dblp_key"] in idx.by_dblp:
        return idx.by_dblp[rec["dblp_key"]]
    if rec.get("eprint") and _base(rec["eprint"]) in idx.by_arxiv:
        return idx.by_arxiv[_base(rec["eprint"])]
    return None


def years_close(entry_year: str, rec: dict) -> bool:
    """A record's year no more than two years from the entry's (a preprint and its published version). The authors
    and identifiers are resolver.title_match_conflict's to judge."""
    y1, y2 = entry_year or "", str(rec.get("year") or "")[:4]
    return not (y1 and y2.isdigit() and abs(int(y1) - int(y2)) > 2)


# ---------------- .tex citations ----------------
# \cite, \citep, \citet, \citeauthor, \citeyear, \Citet, \parencite, \textcite, \autocite, \footcite, \smartcite,
# \supercite, \fullcite, \nocite, ... with optional * and up to two [..] arguments
_CITE = re.compile(r"\\(?:[A-Za-z]*[Cc]ite[A-Za-z]*|nocite)\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^}]*)\}")


def cited_keys(tex: str) -> list[str]:
    """Citation keys used in a .tex file, in order of first use (commented-out lines skipped; \\nocite{*} is
    not a key)."""
    seen: dict[str, None] = {}
    for line in tex.splitlines():
        line = re.sub(r"(?<!\\)%.*", "", line)
        for m in _CITE.finditer(line):
            for k in m.group(1).split(","):
                k = k.strip()
                if k and k != "*":
                    seen.setdefault(k, None)
    return list(seen)

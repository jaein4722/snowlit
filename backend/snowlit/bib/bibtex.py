"""Minimal, lossless BibTeX helpers.

Design rule: the BibTeX string we got from an authoritative source (DBLP,
publisher via DOI, arXiv) is stored *verbatim*. We never regenerate an entry
from fields. The only edits we ever make are:

  * replacing the citation key, and
  * wrapping acronyms / proper nouns in the title with braces,

and both are done as surgical string edits so every other byte survives.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_ENTRY_HEAD = re.compile(r"@\s*([A-Za-z]+)\s*([{(])\s*([^,\s]*)\s*,", re.S)


@dataclass
class Entry:
    type: str
    key: str
    fields: dict[str, str] = field(default_factory=dict)
    raw: str = ""


def _read_value(s: str, i: int) -> tuple[str, int]:
    """Read a field value starting at s[i]; returns (value_without_outer_delims, end_index)."""
    n = len(s)
    while i < n and s[i].isspace():
        i += 1
    parts: list[str] = []
    while i < n:
        c = s[i]
        if c == "{":
            depth, j = 1, i + 1
            while j < n and depth:
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                j += 1
            parts.append(s[i + 1 : j - 1])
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
            parts.append(s[i + 1 : j])
            i = j + 1
        else:
            m = re.match(r"[A-Za-z0-9_\-:.]+", s[i:])
            if not m:
                break
            parts.append(m.group(0))
            i += m.end()
        while i < n and s[i].isspace():
            i += 1
        if i < n and s[i] == "#":  # string concatenation
            i += 1
            while i < n and s[i].isspace():
                i += 1
            continue
        break
    return "".join(parts), i


def parse_entries(text: str) -> list[Entry]:
    """Parse every @type{key, ...} entry. Ignores @comment/@string/@preamble."""
    out: list[Entry] = []
    pos = 0
    while True:
        m = _ENTRY_HEAD.search(text, pos)
        if not m:
            break
        etype, opener, key = m.group(1).lower(), m.group(2), m.group(3)
        closer = "}" if opener == "{" else ")"
        # find end of entry by brace matching from the opener
        depth, j = 1, m.start(2) + 1
        while j < len(text) and depth:
            ch = text[j]
            if ch == "\\":
                j += 2
                continue
            if ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
            j += 1
        raw = text[m.start() : j]
        if etype in {"comment", "string", "preamble"}:
            pos = j
            continue
        fields: dict[str, str] = {}
        i = m.end()
        body_end = j - 1
        while i < body_end:
            fm = re.compile(r"\s*([A-Za-z][A-Za-z0-9_\-]*)\s*=", re.S).match(text, i)
            if not fm:
                break
            name = fm.group(1).lower()
            val, i = _read_value(text, fm.end())
            fields[name] = val
            while i < body_end and text[i] in " \t\r\n,":
                i += 1
        out.append(Entry(etype, key, fields, raw.strip()))
        pos = j
    return out


def parse_entry(text: str) -> Entry | None:
    e = parse_entries(text)
    return e[0] if e else None


def set_key(raw: str, new_key: str) -> str:
    m = _ENTRY_HEAD.search(raw)
    if not m:
        return raw
    return raw[: m.start(3)] + new_key + raw[m.end(3) :]


def _field_span(raw: str, name: str) -> tuple[int, int] | None:
    """Return (start, end) of the *inside* of a braced field value."""
    m = re.search(r"(^|[,\s])" + re.escape(name) + r"\s*=\s*\{", raw, re.I)
    if not m:
        return None
    start = m.end()
    depth, j = 1, start
    while j < len(raw) and depth:
        if raw[j] == "\\":
            j += 2
            continue
        if raw[j] == "{":
            depth += 1
        elif raw[j] == "}":
            depth -= 1
        j += 1
    return start, j - 1


# Words that must keep their capitalisation in titles. Anything with an
# uppercase letter after the first character (CNN, ResNet, SAM2, ViT, iPhone)
# is protected automatically; this list catches capitalised proper nouns.
PROPER_NOUNS = {
    "Transformer", "Transformers", "Gaussian", "Bayesian", "Markov", "Euclidean",
    "Riemannian", "Hessian", "Fisher", "Langevin", "Monte", "Carlo", "Fourier",
    "Laplacian", "Wasserstein", "Lipschitz", "Hilbert", "Boltzmann", "Shapley",
    "Kalman", "Newton", "Adam", "English", "Chinese", "Korean", "Japanese",
    "ImageNet", "COCO", "Wikipedia", "GitHub", "Python", "PyTorch",
}


def _needs_protection(word: str) -> bool:
    core = word.strip(".,:;!?()[]'\"")
    if not core or not any(c.isalpha() for c in core):
        return False
    if core in PROPER_NOUNS:
        return True
    # uppercase anywhere after the first letter, or a letter+digit mix like SAM2, 3D
    if any(c.isupper() for c in core[1:]):
        return True
    if re.search(r"[A-Za-z]\d|\d[A-Za-z]", core) and any(c.isupper() for c in core):
        return True
    return False


def protect_title(raw: str) -> str:
    """Wrap acronyms/proper nouns in the title with braces, outside existing braces."""
    span = _field_span(raw, "title")
    if not span:
        return raw
    s, e = span
    title = raw[s:e]
    out: list[str] = []
    depth = 0
    i = 0
    buf = ""

    def flush(b: str) -> str:
        # protect token by token, keep whitespace
        toks = re.split(r"(\s+|-)", b)
        res = []
        for t in toks:
            if t and not t.isspace() and t != "-" and _needs_protection(t):
                lead = re.match(r"^[(\[\"']*", t).group(0)
                trail = re.search(r"[.,:;!?)\]\"']*$", t).group(0)
                core = t[len(lead) : len(t) - len(trail)] if trail else t[len(lead) :]
                res.append(f"{lead}{{{core}}}{trail}")
            else:
                res.append(t)
        return "".join(res)

    while i < len(title):
        c = title[i]
        if c == "\\" and depth == 0:
            # LaTeX command (e.g. \"o, \textit): keep it and its argument intact
            m = re.match(r"\\([A-Za-z]+|.)\s*(\{[^{}]*\})?", title[i:])
            out.append(flush(buf))
            buf = ""
            out.append(m.group(0))
            i += m.end()
            continue
        if c == "{":
            if depth == 0:
                out.append(flush(buf))
                buf = ""
            depth += 1
            out.append(c)
        elif c == "}":
            depth -= 1
            out.append(c)
        elif depth > 0:
            out.append(c)
        else:
            buf += c
        i += 1
    out.append(flush(buf))
    return raw[:s] + "".join(out) + raw[e:]


_STOP = {"a", "an", "the", "on", "of", "for", "in", "to", "and", "with", "via", "towards", "toward", "is", "are", "from", "by", "at"}


_LETTER_MACROS = {"i": "i", "j": "j", "l": "l", "L": "L", "o": "o", "O": "O", "ss": "ss", "aa": "a", "AA": "A",
                  "ae": "ae", "AE": "AE", "oe": "oe", "OE": "OE"}
_LETTER_RE = re.compile(r"\\(ss|aa|AA|ae|AE|oe|OE|i|j|l|L|o|O)(?:\{\}|\s+|(?![A-Za-z]))")  # TeX: a space after \ss is eaten, after \ss{} kept


def letters(s: str) -> str:
    """{\\ss} -> ss, {\\l} -> l, \\'{\\i} -> \\'{i}: special-letter macros become plain letters before
    accents and braces are stripped (otherwise "Wei{\\ss}" would turn into "Wei")."""
    return _LETTER_RE.sub(lambda m: _LETTER_MACROS[m.group(1)], s)


_UNICODE_LETTERS = str.maketrans({"Ł": "L", "ł": "l", "Ø": "O", "ø": "o", "ß": "ss", "Æ": "AE", "æ": "ae",
                                  "Œ": "OE", "œ": "oe", "Đ": "D", "đ": "d", "ı": "i", "Þ": "Th", "þ": "th",
                                  "Ð": "D", "ð": "d", "Ħ": "H", "ħ": "h", "ȷ": "j"})


def _ascii(s: str) -> str:
    s = letters(s).translate(_UNICODE_LETTERS)  # letters with no decomposition (NFKD would drop them)
    s = re.sub(r"\\[A-Za-z]+\s*|[{}\\'\"`^~]", "", s)
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def make_key(entry: Entry, pattern: str = "{auth}{year}{title}") -> str:
    """Build a citation key like kirillov2023segment.

    Pattern tokens: {auth} first author's last name, {year}, {title} first
    non-stopword of the title, {Title} same but capitalised.
    """
    authors = entry.fields.get("author", "")
    first = re.split(r"\s+and\s+", authors.strip())[0] if authors.strip() else "anon"
    if "," in first:
        last = first.split(",")[0]
    else:
        last = first.split()[-1] if first.split() else "anon"
    last = re.sub(r"[^a-z]", "", _ascii(last).lower()) or "anon"
    year = re.sub(r"\D", "", entry.fields.get("year", ""))[:4]
    words = [re.sub(r"[^a-z0-9]", "", w) for w in _ascii(entry.fields.get("title", "")).lower().split()]
    words = [w for w in words if w and w not in _STOP]
    tw = words[0] if words else ""
    return (pattern.replace("{auth}", last).replace("{year}", year)
            .replace("{Title}", tw.capitalize()).replace("{title}", tw))


_UNICODE_MACROS = {"i": "ı", "j": "ȷ", "l": "ł", "L": "Ł", "o": "ø", "O": "Ø", "ss": "ß", "aa": "å", "AA": "Å",
                   "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ"}
# accent command -> combining mark (the reverse of render._ACCENTS)
_MARKS = {"`": "\u0300", "'": "\u0301", "^": "\u0302", "~": "\u0303", '"': "\u0308", "r": "\u030A", "c": "\u0327",
          "v": "\u030C", "=": "\u0304", ".": "\u0307", "u": "\u0306", "H": "\u030B", "k": "\u0328", "d": "\u0323",
          "b": "\u0331"}
# \"u  \"{u}  \'{\i}  \'\i  \c{c}  \c c: the letter is one character, a braced one, or the dotless i/j macro
_ACCENT_RE = re.compile(r"""\\(?:([`'^~"=.])\s*|([rcvuHkdb])(?:\s+|(?=\{)))(\{\\?[^\W\d_]\}|\\[ij](?![A-Za-z])\s*|[A-Za-z])""")


def _accent(m: re.Match) -> str:
    base = re.sub(r"[{}\\\s]", "", m.group(3))  # \'{\i} is set as í; TeX eats the space after \i
    return unicodedata.normalize("NFC", base + _MARKS[m.group(1) or m.group(2)])


def strip_latex(s: str) -> str:
    """BibTeX field text -> plain Unicode for display and lookups: {\\"u} -> ü, {\\ss} -> ß, \\& -> &, ~ -> space;
    braces and other macros are dropped. Comparisons fold the result further (norm_title, _ascii)."""
    while (t := _ACCENT_RE.sub(_accent, s)) != s:  # stacked accents, innermost first: \~{\^{e}} -> ễ
        s = t
    s = _LETTER_RE.sub(lambda m: _UNICODE_MACROS[m.group(1)], s)
    s = re.sub(r"\\[A-Za-z]+\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\([&%$#_{}])", r"\1", s)
    s = re.sub(r"\\[A-Za-z]+\s*|\\.", "", s)
    s = s.replace("~", " ")
    return re.sub(r"\s+", " ", s.replace("{", "").replace("}", "")).strip()


def norm_title(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _ascii(strip_latex(s)).lower())

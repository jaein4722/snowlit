"""PDF text extraction and first-page metadata sniffing (PyMuPDF)."""
from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from .bib.resolver import find_arxiv_id, find_doi


TEXT_VERSION = 2  # bump when extract_pages() changes, so cached page text is extracted again


def extract_pages(path: Path) -> list[str]:
    """Page text in the PDF's own reading order. Sorting by position (sort=True) runs the two columns of a
    two-column paper together line by line; the stored order keeps each column whole (99% of paragraphs
    intact vs 41%, measured on 15 papers)."""
    with pymupdf.open(path) as doc:
        pages = []
        for page in doc:
            t = page.get_text("text")
            t = re.sub(r"-\n(?=[a-z])", "", t)  # de-hyphenate line breaks
            pages.append(t)
        return pages


def page_count(path: Path) -> int:
    if not path.exists():
        return 0
    with pymupdf.open(path) as doc:
        return doc.page_count


def page_blocks(path: Path, page: int) -> list[dict]:
    """The page's paragraphs for the reader: id, text, boxes as page fractions [x, y, w, h] and the font size as a
    fraction of the page height (fs). The paragraphs themselves come from paragraphs.page_paragraphs()."""
    from .paragraphs import page_paragraphs
    paras, W, H = page_paragraphs(path, page)
    out = []
    for p in paras:
        rects = [[round(x0 / W, 4), round(y0 / H, 4), round((x1 - x0) / W, 4), round((y1 - y0) / H, 4)]
                 for x0, y0, x1, y1 in p["boxes"]]
        out.append({"id": p["id"], "text": p["text"], "rect": rects[0], "rects": rects, "fs": round(p["size"] / H, 5)})
    return out


def first_page_text(path: Path) -> str:
    with pymupdf.open(path) as doc:
        return doc[0].get_text("text") if doc.page_count else ""


def _title(rows: list[tuple[float, float, set[float], str]]) -> str:
    """The title among page 1's lines (top, bottom, span sizes, text): the first line set in the largest size and
    the lines right above and below it set in the same sizes. A title in small caps mixes two sizes (17pt
    initials, 14pt for the rest of each word), and a line of it may have no initial at all ("MULTIMODAL"), so a
    line belongs when every size in it is one of the title's; a footnote mark's tiny size is left out."""
    if not rows:
        return ""
    rows = sorted(rows, key=lambda r: r[0])
    best = max(max(r[2]) for r in rows)
    i = next(i for i, r in enumerate(rows) if max(r[2]) == best)
    big = lambda r: {s for s in r[2] if s >= best * 0.6}
    sizes = big(rows[i])
    fits = lambda r: bool(big(r)) and all(any(abs(s - t) < 0.3 for t in sizes) for s in big(r))
    first = last = i
    while first > 0 and fits(rows[first - 1]) and rows[first][0] - rows[first - 1][1] < best:
        first -= 1
    while last + 1 < len(rows) and fits(rows[last + 1]) and rows[last + 1][0] - rows[last][1] < best:
        last += 1
    return " ".join(r[3] for r in rows[first:last + 1]).strip()


def sniff(path: Path) -> dict:
    """Guess title / arXiv id / DOI from an arbitrary paper PDF."""
    out = {"title": "", "arxiv_id": "", "doi": ""}
    with pymupdf.open(path) as doc:
        if doc.page_count == 0:
            return out
        meta = doc.metadata or {}
        first = doc[0]
        text = first.get_text("text")
        # Title: the largest horizontal lines in the top half of page 1 (see _title). Lines run sideways (the
        # arXiv stamp on the left margin, 20pt) are skipped.
        rows, margin = [], []
        h = first.rect.height
        for b in first.get_text("dict").get("blocks", []):
            for ln in b.get("lines", []):
                spans = ln.get("spans", [])
                txt = "".join(sp.get("text", "") for sp in spans).strip()
                if tuple(round(x) for x in ln.get("dir", (1, 0))) != (1, 0):
                    margin.append(txt)
                    continue
                if len(txt) < 2 or not spans or ln["bbox"][1] > h * 0.5:
                    continue
                sizes = {round(sp.get("size", 0), 1) for sp in spans if sp.get("text", "").strip()}
                rows.append((ln["bbox"][1], ln["bbox"][3], sizes, txt))
        # arXiv stamps "arXiv:2304.02643v1 [cs.CV] ..." on the left margin of page 1
        out["arxiv_id"] = find_arxiv_id(" ".join(margin)) or find_arxiv_id(text[:4000]) or ""
        out["doi"] = find_doi(text[:6000]) or find_doi(meta.get("subject", "") or "") or ""
        cand = _title(rows)
        mt = (meta.get("title") or "").strip()
        if 10 <= len(cand) <= 300 and not re.match(r"(?i)^arxiv", cand):
            out["title"] = re.sub(r"\s+", " ", cand)
        elif len(mt) > 10 and not mt.lower().endswith((".pdf", ".dvi", ".tex")):
            out["title"] = mt
    return out

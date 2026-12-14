"""Where the display equations are on each page, read from the PDF's fonts (no AI, no network).

LaTeX sets mathematics in its own fonts (CMMI italic letters, CMSY symbols, CMEX big operators,
and CMR digits/operators when the body text is not Computer Modern; STIX, Latin Modern Math,
Cambria Math in other toolchains). A line made mostly of those fonts, with hardly any ordinary
words, is a math line; neighbouring math lines (fraction bars split numerator and denominator
into separate lines, multi-line derivations) are merged into one block, and an equation number
"(3)" at the right edge joins it. The reader shows an "fx" button over each block; recognising
the LaTeX itself is a separate, user-triggered step.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from pathlib import Path

import pymupdf

VERSION = 2
GAP = 0.7  # rows closer than this many line heights belong to one display
_ALWAYS_MATH = re.compile(r"(?i)^(cmmi|cmsy|cmex|cmmib|cmbsy|msam|msbm|eufm|eusm|euex|rsfs|lmmath|stix.*math|"
                          r"stixgeneral-?(italic|bolditalic)|stixnonuni|stixsiz|cambriamath|txmi|txsy|txex|pxmi|pxsy|pxex|esint|stmary|"
                          r"mnsymbol|xits|asana|latinmodernmath|mathematicalpi|libertinemath|tex-math|ntxmi|ntxsy|ntxex|symbol$)")
_CM_TEXT = re.compile(r"(?i)^(cmr|cmbx|cmti|cmss|cmtt|cmsl|lmroman|sfrm|sfbx|sfti)")
_NUMBER = re.compile(r"^\(\s*[A-Z]?\d{1,3}[a-z]?(?:\.\d{1,3})?\s*\)$")
_ALGO = re.compile(r"^\s*\d{1,2}:")
_TICKS = re.compile(r"^[\d\s.,−\-+%×]+$")
_CONNECTIVES = {"where", "and", "with", "for", "subject", "otherwise", "then", "s.t", "since", "thus", "hence"}
_WORD = re.compile(r"[A-Za-z]{3,}")
_MATH_CHARS = set("=+−-×·∑∏∫∮∂∇√∞≤≥≠≈≡∝∈∉⊂⊆⊃∪∩→←↔⇒⇔∀∃∼′‖|^_")


def _font(name: str) -> str:
    return re.sub(r"^[A-Z]{6}\+", "", name or "")


def _math_spans(spans: list[dict], cm_body: bool) -> tuple[int, int, int, int, int]:
    """(math chars, all non-space chars, ordinary words of 3+ letters and their letters, outside math fonts,
    digits and brackets in text fonts: they belong to both prose and formulas)."""
    math = total = words = letters = neutral = 0
    for s in spans:
        text = s["text"]
        n = len(text.replace(" ", ""))
        if not n:
            continue
        is_math = _is_math_font(s["font"], cm_body)
        total += n
        if is_math:
            math += n
        else:
            found = _WORD.findall(text)
            words += len(found)
            letters += sum(map(len, found))
            math += sum(1 for ch in text if ch in _MATH_CHARS or "Ͱ" <= ch <= "Ͽ")
            neutral += sum(1 for ch in text if ch.isdigit() or ch in "()[]{},.;:/")
    return math, total, words, letters, neutral


def _segments(spans: list[dict]) -> list[list[dict]]:
    """Cut a text line where a wide gap separates its parts (an equation and its number, table cells)."""
    out: list[list[dict]] = []
    spaced = False
    for i, sp in enumerate(spans):
        if not sp["text"].strip():
            spaced = True
            continue
        gap = sp["bbox"][0] - out[-1][-1]["bbox"][2] if out else 0.0
        last = all(not t["text"].strip() for t in spans[i + 1:])
        number = last and (spaced or gap > 2) and bool(_NUMBER.match(sp["text"].strip()))
        if out and gap <= 1.5 * max(sp["size"], 4) and not number:
            out[-1].append(sp)
        else:
            out.append([sp])
        spaced = False
    return out


def _is_math_font(font: str, cm_body: bool) -> bool:
    f = _font(font)
    return bool(_ALWAYS_MATH.match(f)) or (not cm_body and bool(_CM_TEXT.match(f)))


def _lead(spans: list[dict], cm_body: bool) -> str:
    """The word a segment starts with, when it is set in a text font ("" for math)."""
    if _is_math_font(spans[0]["font"], cm_body):
        return ""
    m = _WORD.match(spans[0]["text"].strip())
    return m.group(0).lower() if m else ""


def _not_equation(blk: dict) -> bool:
    text = blk["text"]
    if sum(ch.isalnum() for ch in text) < 2:
        return True  # check marks, dashes, lone symbols
    if _TICKS.match(text):
        return True  # axis tick labels, a column of numbers
    labelled = sum(1 for lead in blk["leads"] if lead and lead not in _CONNECTIVES)
    return labelled * 2 > blk["rows"]  # rows that start with a label: a table


def _column_of(line: dict, W: float, two: bool) -> int:
    if not two:
        return 0
    mid = W / 2
    if line["x1"] <= mid + 4:
        return 0
    if line["x0"] >= mid - 4:
        return 1
    return 2  # spans the gutter (full-width figure, caption, equation*)


def _rows(lines: list[dict]) -> list[list[dict]]:
    """Lines that share a band of height (pieces of one printed line PyMuPDF split apart)."""
    rows: list[dict] = []
    for l in sorted(lines, key=lambda l: (l["y0"], l["x0"])):
        h = l["y1"] - l["y0"]
        for r in rows:
            if min(r["y1"], l["y1"]) - max(r["y0"], l["y0"]) >= 0.5 * min(h, r["h"]):
                r["lines"].append(l)
                r["y0"], r["y1"] = min(r["y0"], l["y0"]), max(r["y1"], l["y1"])
                break
        else:
            rows.append({"y0": l["y0"], "y1": l["y1"], "h": h, "lines": [l]})
    return [r["lines"] for r in rows]


def _continues_paragraph(blk: dict, col_lines: list[dict], margin: float | None, lh: float) -> bool:
    """Inline math that fills a line of its own (the end of a paragraph, the start of a sentence):
    it starts at the text margin and sits at normal line spacing next to prose."""
    if margin is None or abs(blk["x0"] - margin) > 3:
        return False
    for l in col_lines:
        if l["total"] <= 20 or l["math"] / max(l["total"], 1) >= 0.5:
            continue
        gap = max(blk["y0"] - l["y1"], l["y0"] - blk["y1"])
        if -0.5 * lh < gap < 0.6 * lh and min(l["x1"], blk["x1"]) - max(l["x0"], blk["x0"]) > 0:
            return True
    return False


def _figure_or_table(r: pymupdf.Rect, drawings: list, images: list, lh: float) -> bool:
    for img in images:
        if r.intersects(img) and (r & img).get_area() > 0.1 * r.get_area():
            return True  # text over an embedded picture: a figure
    near = r + (-1.5 * lh, -1.5 * lh, 1.5 * lh, 1.5 * lh)
    inside = r + (-1, -1, 1, 1)
    shapes = 0
    for d in drawings:
        dr = d["rect"]
        if dr.height <= 1.6:  # a rule: fraction bar, overline, table rule
            edge = dr.y0 < r.y0 + 0.3 * lh or dr.y1 > r.y1 - 0.3 * lh
            close = r.y0 - 0.9 * lh < dr.y0 < r.y1 + 0.9 * lh
            if edge and close and dr.width >= 0.6 * r.width \
                    and min(dr.x1, r.x1) - max(dr.x0, r.x0) > 0.5 * r.width:
                return True  # a rule right above or below: a table row
        centre = (dr.tl + dr.br) / 2
        if near.contains(centre) and not dr.contains(r) and (dr.height > 1.6 or not inside.contains(centre)):
            shapes += 1  # curves, bars, ticks, grid lines (fraction bars aside): a plot or diagram
    return shapes >= 3


def region_key(page: int, rect: list[float]) -> str:
    return f"{page}:" + ":".join(str(round(float(v) * 10000)) for v in rect)


def _capture_clip(page, coords):
    x, y, w, h = coords
    bounds = page.rect
    clip = pymupdf.Rect(x * bounds.width, y * bounds.height,
                        (x + w) * bounds.width, (y + h) * bounds.height) & bounds
    if clip.is_empty:
        raise ValueError("empty region")
    return clip


def _capture_image(page, clip):
    # Bound raster work even for a capture covering an unusually large page.
    zoom = min(2, 1024 / max(clip.width, clip.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, colorspace=pymupdf.csGRAY)
    return pix.width, pix.height, pix.digest


def _same_capture(before, after, coords):
    a, b = _capture_clip(before, coords), _capture_clip(after, coords)
    text = before.get_text("text", clip=a * before.derotation_matrix).split()
    if text and text == after.get_text("text", clip=b * after.derotation_matrix).split():
        return True
    return _capture_image(before, a) == _capture_image(after, b)


def retained_edits(store: dict, previous: Path, replacement: bytes) -> list[dict]:
    """Keep manual LaTeX if its page region still shows the same text or image.
    An unreadable PDF or an unrecognised saved region is insufficient evidence to erase an edit."""
    edits = [item for item in store.get("items", []) if item.get("provider") == "edited"]
    if not edits:
        return []
    kept = []
    try:
        with pymupdf.open(previous) as old, pymupdf.open(stream=replacement, filetype="pdf") as new:
            for item in edits:
                try:
                    page, x, y, w, h = map(int, item["key"].split(":"))
                    if not 1 <= page <= len(old):
                        kept.append(item)
                        continue
                    if page > len(new):
                        continue
                    coords = [v / 10000 for v in (x, y, w, h)]
                    if _same_capture(old[page - 1], new[page - 1], coords):
                        kept.append(item)
                except (KeyError, AttributeError, ArithmeticError, ValueError, RuntimeError):
                    kept.append(item)
    except (OSError, ValueError, RuntimeError):
        return edits
    return kept


def detect(pdf_path: str | Path) -> dict:
    with pymupdf.open(str(pdf_path)) as doc:
        return _detect(doc)


def _detect(doc: pymupdf.Document) -> dict:
    body_fonts: Counter = Counter()
    for page in list(doc)[:4]:
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    body_fonts[_font(s["font"])] += len(s["text"])
    body = body_fonts.most_common(1)[0][0] if body_fonts else ""
    cm_body = bool(_CM_TEXT.match(body))  # Computer Modern body text: CMR is prose, not math

    pages: dict[int, list[dict]] = {}
    for pno, page in enumerate(doc, 1):
        W, H = page.rect.width, page.rect.height
        lines = []
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for spans in _segments(l["spans"]):
                    text = "".join(s["text"] for s in spans).strip()
                    math, total, words, letters, neutral = _math_spans(spans, cm_body)
                    x0, y0 = min(s["bbox"][0] for s in spans), min(s["bbox"][1] for s in spans)
                    x1, y1 = max(s["bbox"][2] for s in spans), max(s["bbox"][3] for s in spans)
                    if y0 < H * 0.04 or y1 > H * 0.96:
                        continue  # running heads, page numbers
                    lines.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "text": text, "math": math,
                                  "total": total, "words": words, "letters": letters, "neutral": neutral,
                                  "lead": _lead(spans, cm_body),
                                  "number": bool(_NUMBER.match(text))})
        if not lines:
            continue
        heights = [l["y1"] - l["y0"] for l in lines if l["total"] > 20]
        lh = statistics.median(heights) if heights else 10.0
        prose = [l for l in lines if l["total"] > 20]
        mid = W / 2
        left = sum(1 for l in prose if l["x1"] < mid)
        right = sum(1 for l in prose if l["x0"] > mid)
        two = left >= 5 and right >= 5 and left + right > len(prose) * 0.6

        by_col: dict[int, list[dict]] = {}
        for l in lines:
            by_col.setdefault(_column_of(l, W, two), []).append(l)
        numbers = [l for l in lines if l["number"]]
        math_rows = []
        for col, col_lines in by_col.items():
            for row in _rows([l for l in col_lines if not l["number"]]):
                math = sum(l["math"] for l in row)
                total = sum(l["total"] for l in row)
                words = sum(l["words"] for l in row)
                letters = sum(l["letters"] for l in row)
                row.sort(key=lambda l: l["x0"])
                rest = total - sum(l["neutral"] for l in row)  # a matrix row of digits in a CM paper
                if total >= 1 and math and math / max(rest, 1) >= 0.5 and words <= 3 and letters <= 14 \
                        and not _ALGO.match(row[0]["text"]):  # numbered algorithm steps
                    math_rows.append({"col": col, "x0": min(l["x0"] for l in row), "y0": min(l["y0"] for l in row),
                                      "x1": max(l["x1"] for l in row), "y1": max(l["y1"] for l in row),
                                      "chars": total, "text": " ".join(l["text"] for l in row),
                                      "lead": row[0]["lead"]})
        math_rows.sort(key=lambda r: (r["col"], r["y0"], r["x0"]))
        blocks: list[dict] = []
        for r in math_rows:  # stack rows of one display: fractions, limits, aligned derivations
            for blk in blocks:
                near = r["y0"] - blk["y1"] < lh * GAP and blk["y0"] - r["y1"] < lh * GAP
                overlap = min(r["x1"], blk["x1"]) - max(r["x0"], blk["x0"]) > -lh
                if blk["col"] == r["col"] and near and overlap:
                    blk.update(x0=min(blk["x0"], r["x0"]), y0=min(blk["y0"], r["y0"]),
                               x1=max(blk["x1"], r["x1"]), y1=max(blk["y1"], r["y1"]))
                    blk["chars"] += r["chars"]
                    blk["rows"] += 1
                    blk["leads"].append(r["lead"])
                    blk["text"] += " " + r["text"]
                    break
            else:
                blocks.append({**r, "rows": 1, "leads": [r["lead"]], "number": None})

        margins = {}
        for col, col_lines in by_col.items():
            starts = Counter(round(l["x0"]) for l in col_lines if l["total"] > 20)
            if starts:
                margins[col] = starts.most_common(1)[0][0]
        drawings = page.get_drawings()
        images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        out = []
        for blk in blocks:
            if blk["chars"] < 4 or blk["x1"] - blk["x0"] < 25 or blk["x1"] - blk["x0"] > W * 0.9:
                continue  # stray symbols, axis labels
            if _not_equation(blk):
                continue
            if _continues_paragraph(blk, by_col.get(blk["col"], []), margins.get(blk["col"]), lh):
                continue
            rect = pymupdf.Rect(blk["x0"], blk["y0"], blk["x1"], blk["y1"])
            if _figure_or_table(rect, drawings, images, lh):
                continue
            for n in numbers:  # an equation number on the same band, to the right
                mid_y = (n["y0"] + n["y1"]) / 2
                if blk["y0"] - lh * 0.6 <= mid_y <= blk["y1"] + lh * 0.6 and n["x1"] >= blk["x1"] - 2 \
                        and n["x0"] > (blk["x0"] + blk["x1"]) / 2 \
                        and _column_of(n, W, two) in (blk["col"], 2 if two else 0):
                    blk["number"] = n["text"].strip("() ")
            pad = 3.0
            x0, y0 = max(0.0, blk["x0"] - pad), max(0.0, blk["y0"] - pad)
            x1, y1 = min(W, blk["x1"] + pad), min(H, blk["y1"] + pad)
            out.append({"rect": [round(x0 / W, 5), round(y0 / H, 5), round((x1 - x0) / W, 5), round((y1 - y0) / H, 5)],
                        "number": blk["number"], "text": blk["text"][:200]})
        if out:
            out.sort(key=lambda e: (e["rect"][1], e["rect"][0]))
            pages[pno] = out
    return {"version": VERSION, "body_font": body, "pages": {str(k): v for k, v in pages.items()}}

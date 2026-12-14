"""Paragraph translation: paragraphs found by code, translated per paragraph, kept as notes and as a file."""
import json

import pymupdf
import pytest

from snowlit.ai.features import _parse_blocks
from snowlit.pdftext import page_blocks


def two_paragraph_pdf(blank_page=False) -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_textbox(pymupdf.Rect(72, 72, 300, 160), "Introduction to the problem of segmenting anything in images.", fontsize=10)
    p.insert_textbox(pymupdf.Rect(72, 200, 300, 300), "We propose a promptable model trained on a large dataset of masks.", fontsize=10)
    p.insert_text((300, 800), "3", fontsize=9)  # a page number: not a paragraph
    if blank_page:
        doc.new_page()  # e.g. a full-page figure: nothing to translate
    return doc.tobytes()


def test_page_blocks_finds_paragraphs_with_page_fractions(tmp_path):
    f = tmp_path / "p.pdf"
    f.write_bytes(two_paragraph_pdf())
    bs = page_blocks(f, 1)
    assert [b["id"] for b in bs] == ["b0", "b1"]
    assert bs[0]["text"].startswith("Introduction") and bs[1]["text"].startswith("We propose")
    x, y, w, h = bs[1]["rect"]
    assert 0 < x < 0.2 and 0.2 < y < 0.4 and 0 < w < 1 and 0 < h < 0.2 and bs[1]["rects"] == [bs[1]["rect"]]
    assert abs(bs[1]["fs"] - 10 / 842) < 0.002
    with pytest.raises(ValueError):
        page_blocks(f, 2)
    f.write_bytes(two_paragraph_pdf(blank_page=True))
    assert page_blocks(f, 2) == []


def test_parse_blocks_keeps_known_markers_only():
    out = _parse_blocks("[b0] 첫 문단\n여러 줄\n[b1] 둘째\n[b9] 없는 문단", {"b0", "b1"})
    assert out == {"b0": "첫 문단\n여러 줄", "b1": "둘째"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, server
    from snowlit.ai import providers as P
    calls = []

    class Fake(P.Provider):
        kind = "fake"

        async def stream(self, system, messages, images=None, max_tokens=4000):
            calls.append(messages[-1].content)
            if "[b0]" in messages[-1].content:
                yield {"t": "delta", "text": "[b0] 문제 소개\n[b1] 프롬프트 가능한 모델을 제안한다"}
            else:
                yield {"t": "delta", "text": "번역문"}

    monkeypatch.setitem(P.TYPES, "fake", Fake)
    server._state.clear()
    c = config.load()
    c["providers"]["fake"] = {"type": "fake"}
    c["features"]["translate"] = "fake"
    config.save(c)
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    p = server.lib().create_paper({"title": "Segment Anything"}, two_paragraph_pdf(blank_page=True))
    yield tc, p["id"], calls, server
    server._state.clear()


def stream(tc, url, body):
    lines = [json.loads(x) for x in tc.post(url, json=body).text.splitlines() if x.strip()]
    assert lines[-1]["t"] == "done", lines[-1]
    return lines[-1]["result"]


def test_block_translation_is_cached_and_exported(client):
    tc, pid, calls, server = client
    before = tc.get(f"/api/papers/{pid}/blocks/1").json()
    assert [b["id"] for b in before["blocks"]] == ["b0", "b1"] and "items" not in before  # no AI call
    r = stream(tc, f"/api/papers/{pid}/stream/translate-blocks", {"page": 1})
    assert r["items"] == {"b0": "문제 소개", "b1": "프롬프트 가능한 모델을 제안한다"} and r["provider"] == "fake"
    assert stream(tc, f"/api/papers/{pid}/stream/translate-blocks", {"page": 1})["items"]["b0"] == "문제 소개"
    assert len(calls) == 1                                                   # the second time came from the cache
    assert tc.get(f"/api/papers/{pid}/blocks/1").json()["items"]["b1"].startswith("프롬프트")
    assert tc.get(f"/api/papers/{pid}/translation").json()["total"] == 2
    empty = stream(tc, f"/api/papers/{pid}/stream/translate-blocks", {"page": 2})
    assert empty["blocks"] == [] and empty["items"] == {} and len(calls) == 1   # a blank page: done, no AI call
    st = tc.post(f"/api/papers/{pid}/translation/export").json()
    assert st["done"] == [1, 2] and st["total"] == 2
    md = (server.lib().pdir(pid) / "translation.md").read_text(encoding="utf-8")
    assert "\r" not in md and md.startswith("# Segment Anything") and "## [p.1]" in md and "프롬프트 가능한 모델을 제안한다" in md
    assert tc.get(f"/api/papers/{pid}/translation").json()["file"] == md


def test_selection_translation_becomes_a_note(client):
    tc, pid, calls, _ = client
    note = stream(tc, f"/api/papers/{pid}/stream/translate-note", {"text": "We propose a model.", "page": 1})
    assert note["source"] == "We propose a model." and note["text"] == "번역문" and note["page"] == 1
    assert tc.get(f"/api/papers/{pid}/ai").json()["translation_notes"]["items"][0]["id"] == note["id"]
    assert tc.delete(f"/api/papers/{pid}/translation-notes/{note['id']}").json() == {"ok": True}
    assert tc.get(f"/api/papers/{pid}/ai").json()["translation_notes"]["items"] == []


def test_text_files_are_whitelisted(tmp_path):
    from snowlit.storage import Library
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    with pytest.raises(ValueError):
        L.write_text(p["id"], "../escape.md", "no")
    with pytest.raises(ValueError):
        L.write_text(p["id"], "bib.json", "no")


def test_paragraphs_follow_the_text_not_the_pdf_blocks(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()  # 595 x 842
    # a title wrapped over two lines, then a two-column body where the left paragraph runs on into the right column
    p.insert_text((72, 80), "Batch Normalization: Accelerating Deep Network", fontsize=17)
    p.insert_text((72, 100), "Training by Reducing Internal Covariate Shift", fontsize=17)
    p.insert_text((300, 40), "Under review as a conference paper", fontsize=8)  # running header
    y = 200
    for line in ["Deep learning has advanced the state of the art in vision", "and speech, and stochastic gradient descent is an"]:
        p.insert_text((72, y), line, fontsize=10); y += 12
    p.insert_text((320, 200), "effective way of training deep networks for many tasks.", fontsize=10)
    p.insert_text((320, 240), "A second paragraph begins here with its own idea entirely.", fontsize=10)
    f = tmp_path / "p.pdf"
    f.write_bytes(doc.tobytes())
    bs = page_blocks(f, 1)
    texts = [b["text"] for b in bs]
    assert texts[0] == "Batch Normalization: Accelerating Deep Network Training by Reducing Internal Covariate Shift"
    assert not any("Under review" in x for x in texts)
    body = next(b for b in bs if b["text"].startswith("Deep learning"))
    assert body["text"].endswith("an effective way of training deep networks for many tasks.") and len(body["rects"]) == 2
    assert texts[-1].startswith("A second paragraph")


def test_old_paragraph_translations_are_redone(client):
    tc, pid, calls, server = client
    server.lib().write_blob(pid, "ai/translate_blocks", {"1": {"items": {"b0": "old"}, "provider": "fake", "at": 1}})
    assert "items" not in tc.get(f"/api/papers/{pid}/blocks/1").json()       # split differently back then
    assert tc.get(f"/api/papers/{pid}/translation").json()["done"] == []


# ---- the translated PDF engine: rows and formulas (paragraphs.py), setting the page (tr_pdf.py)

def _ln(x0, x1, base, size, text, pieces=None, bold=False):
    """A line as paragraphs._line makes it: words as one text piece unless pieces are given."""
    pieces = pieces or [("t", text, bold, None)]
    return {"bbox": (x0, base - 0.75 * size, x1, base + 0.25 * size), "size": size, "base": base, "color": 0,
            "font": "Times-Roman", "bold": bold, "text": text, "pieces": pieces, "px": [x0] * len(pieces)}


def test_formula_parts_cut_into_other_blocks_join_their_row():
    from snowlit.paragraphs import _merge_fragments, _rows
    # "observing that ∑ x = 0 and 1/m ∑ x² = 1, and taking" printed as one row, which the PDF cut into blocks:
    # a sum with its limits, a numerator and a denominator a little above and below, the rest of the row
    left = _ln(72, 130, 189.5, 10, "observing that ")
    total = _ln(132, 150, 189.5, 10, "Σx", [("m", (132, 181, 150, 192), "Σx", None)])
    num = _ln(154, 158, 184.5, 7, "1")                                    # a digit in a text font
    den = _ln(153, 159, 192.5, 7, "m", [("m", (153, 190, 159, 193), "m", None)])
    right = _ln(194, 301, 189.5, 10, "= 1, and taking")
    above = _ln(72, 301, 177.5, 10, "if we neglect this, as can be seen by")
    other_column = _ln(311, 540, 189.5, 10, "the second column starts here and goes on")
    groups = _merge_fragments([[above, left], [total], [num], [den], [right], [other_column]])
    assert sorted(len(g) for g in groups) == [1, 6]                         # the other column stays apart
    rows = _rows(next(g for g in groups if len(g) == 6))
    assert [r["base"] for r in rows] == [177.5, 189.5]
    row = rows[1]
    kinds = [p[0] for p in row["pieces"] if p[0] == "m" or p[1].strip()]
    assert kinds == ["t", "m", "t"]                                         # one formula between the words
    formula = next(q for q in row["pieces"] if q[0] == "m")
    assert sorted(formula[2]) == sorted("Σx1m")                             # sum, numerator, denominator
    assert row["bbox"][1] <= 181 and row["bbox"][3] >= 192.5


def test_a_section_number_cut_off_its_heading_stays_text():
    from snowlit.paragraphs import _rows
    num = _ln(72, 78, 488, 12, "1", bold=True)
    head = _ln(84, 171, 488, 12, "Introduction", bold=True)
    (row,) = _rows([num, head])
    assert row["text"] == "1 Introduction" and all(p[0] == "t" for p in row["pieces"]) and row["bold"]


def test_symbols_and_digits_next_to_a_formula_join_it():
    from snowlit.paragraphs import _math_marks

    def sp(text, font="Times-Roman", size=10):
        return {"text": text, "font": font, "size": size}
    # "observing that x = 0 and": "=" is a math symbol in a text font, "0" joins the formula across the space
    spans = [sp("observing that"), sp(" "), sp("x", "CMMI10"), sp(" "), sp("="), sp(" "), sp("0"), sp(" and")]
    assert _math_marks(spans, 10) == [False, False, True, True, True, True, True, False]
    assert _math_marks([sp("the parameters"), sp(" Θ")], 10) == [False, True]   # Greek in a text font


def test_a_paragraph_runs_on_past_footnotes_into_the_next_column(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()  # 595 x 842
    y = 600
    for line in ["With remarkable zero-shot ability, the model has been applied to",
                 "segmentation [3, 21], object detection [51, 55] and tracking [4, 38, 64]"]:
        p.insert_text((50, y), line, fontsize=10); y += 12
    p.insert_text((64, 760), "* Equal contribution.", fontsize=7)                         # a footnote
    p.insert_text((309, 300), "Figure 1. The histogram of two special distributions.", fontsize=10)
    p.insert_text((309, 402), "and other downstream tasks. However, the model is large.", fontsize=10)
    f = tmp_path / "p.pdf"
    f.write_bytes(doc.tobytes())
    from snowlit.paragraphs import page_paragraphs
    paras, _w, _h = page_paragraphs(f, 1)
    first = next(q for q in paras if q["text"].startswith("With remarkable"))
    assert first["text"].endswith("[4, 38, 64] and other downstream tasks. However, the model is large.")
    assert len(first["boxes"]) == 2


def test_display_math_with_small_labels_is_not_a_paragraph(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 100), "The product of the two matrices can then be formulated as", fontsize=10)
    p.insert_text((150, 125), "a = (b + c)(d + e),", fontsize=10, fontname="Symbol")   # Greek letters, a math font
    p.insert_text((150, 134), "normal distribution", fontsize=6)
    p.insert_text((220, 134), "bimodal distribution", fontsize=6)
    p.insert_text((72, 160), "where the weights and the biases are those of the linear layer.", fontsize=10)
    f = tmp_path / "p.pdf"
    f.write_bytes(doc.tobytes())
    from snowlit.paragraphs import page_paragraphs
    paras, _w, _h = page_paragraphs(f, 1)
    assert not any("distribution" in q["text"] for q in paras)


def test_cjk_line_breaks_keep_punctuation_with_its_character():
    from snowlit.tr_pdf import tokens
    words = [t[1] for t in tokens("我们使用「GPU」训练模型，效果很好。然后（括号）结束") if t[0] == "w"]
    assert "型，" in words and "好。" in words and "（括" in words and "号）" in words and "「GPU」" in words
    assert [t[1] for t in tokens("学習モデル。") if t[0] == "w"][-1] == "ル。"
    words = [t[1] for t in tokens("准确率为95.3%，见https://a.b/c。") if t[0] == "w"]
    assert "95.3%，" in words and "https://a.b/c。" in words                  # numbers and URLs stay whole


def _para(text_width=200.0, runs=None, size=10.0, lines=1):
    base = 100.0
    ls = [{"bbox": (72, base + 12 * i - 8, 72 + text_width, base + 12 * i + 2), "base": base + 12 * i, "size": size,
           "bold": False, "font": "Helvetica", "color": 0, "pieces": [], "text": ""} for i in range(lines)]
    return {"id": "b0", "boxes": [(72, base - 8, 72 + text_width, base + 12 * (lines - 1) + 2)], "size": size,
            "lines": ls, "runs": runs or [], "links": [], "heading": False, "centered": False,
            "floors": [base + 12 * (lines - 1) + 400]}


def test_a_formula_and_the_word_written_against_it_wrap_together():
    from snowlit.tr_pdf import flow
    run = {"rect": (0, 92, 30, 102), "base": 100.0, "text": "x_q"}
    p = _para(text_width=120, runs=[run], lines=3)
    lay = flow("가나다라 마바사아 자차카 ⟦1⟧은 정수이다", p, 10, 1.3, "ko")
    for _base, items in lay:
        kinds = [it[1] for it in items]
        if "m" in kinds:
            i = kinds.index("m")
            assert i + 1 < len(items) and items[i + 1][2] == "은"          # never "⟦1⟧" | "은" across lines


def test_a_full_stop_may_hang_past_the_line_end():
    from snowlit.tr_pdf import _fonts, flow
    f = _fonts()["sans"]
    words = "aaaa bbbb cccc."
    exact = f.text_length("aaaa bbbb cccc", 10)
    p = _para(text_width=exact + 0.1, lines=2)
    lay = flow(words, p, 10, 1.3, "sans")
    assert len(lay) == 1 and lay[0][1][-1][2] == "cccc."


def test_model_output_is_repaired_before_it_is_checked():
    from snowlit.ai.features import _repair, _valid
    marked = "we use ⟦1⟧ and ⟦2⟧ (<a1>Smith</a1>)"
    out = _repair(marked, "우리는 ⟦1⟧과 ⟦2⟧, ⟦2⟧ ⟦7⟧ 쓴다 (<a1>Smith</a1><a3>x</a3>)")
    assert out.count("⟦2⟧") == 1 and "⟦7⟧" not in out and "<a3>" not in out and _valid(marked, out)
    assert not _valid(marked, _repair(marked, "⟦1⟧만 남았다 <a1>Smith</a1>"))     # a lost formula still fails


def _stacked_pdf():
    """Two paragraphs right under each other, a display formula with a fraction bar between other text, and a
    page number: the translations are much longer than the originals."""
    doc = pymupdf.open()
    p = doc.new_page()
    y = 100
    for line in ["Deep networks are hard to train because the input of", "each layer keeps changing during training."]:
        p.insert_text((72, y), line, fontsize=10); y += 12
    for line in ["  We call this internal covariate shift and fix it", "by normalizing the inputs of each layer."]:
        p.insert_text((72, y), line, fontsize=10); y += 12
    p.insert_text((72, 200), "Then the result follows from the definition at once.", fontsize=10)
    p.insert_text((150, 230), "m", fontsize=7)                             # a display fraction m / n
    p.draw_rect(pymupdf.Rect(148, 232, 158, 232.6), color=None, fill=0)
    p.insert_text((150, 240), "n", fontsize=7)
    p.insert_text((300, 800), "3", fontsize=9)
    return doc


def _check_no_overlap(res, page_before, paras):
    from snowlit import tr_pdf
    boxes = [pymupdf.Rect(b) for q in paras if q["id"] in res["set"] for b in q["boxes"]]
    stay = [r for r in tr_pdf._page_lines(page_before) if not any(q.contains((r.tl + r.br) / 2) for q in boxes)]
    inks = list(res["ink"].items())
    for i, (a, ra) in enumerate(inks):
        for b, rb in inks[i + 1:]:
            assert not any(tr_pdf._hits(pymupdf.Rect(x), pymupdf.Rect(y)) for x in ra for y in rb), (a, b)
        assert not any(tr_pdf._hits(pymupdf.Rect(x), t) for x in ra for t in stay), a


def test_translated_paragraphs_never_overlap_each_other_or_the_text_around(tmp_path):
    from snowlit import tr_pdf
    from snowlit.paragraphs import page_paragraphs
    f = tmp_path / "p.pdf"
    f.write_bytes(_stacked_pdf().tobytes())
    paras, _w, _h = page_paragraphs(f, 1)
    assert [q["text"][:4] for q in paras] == ["Deep", "We c", "Then"]
    # a little longer than the originals: each paragraph needs its last line to sit lower than before, which used
    # to run into the first line of the paragraph below
    tx = {q["id"]: "깊은 신경망은 학습 중에 각 층의 입력이 계속 바뀌기 때문에 학습시키기 어렵다 그래서 더 어렵다"
          for q in paras}
    before = pymupdf.open(f)
    doc = pymupdf.open(f)
    res = tr_pdf.set_page(doc, 0, paras, tx)
    assert res["set"] == ["b0", "b1", "b2"] and res["kept"] == []
    _check_no_overlap(res, before[0], paras)
    words = [w[4] for w in doc[0].get_text("words")]
    assert "3" in words and "m" in words and "n" in words                   # the text outside is untouched
    gone = {"b0": "Deep", "b1": "covariate", "b2": "definition"}
    assert not any(gone[i] in words for i in res["set"])                     # no original words left behind


def test_a_fraction_bar_moves_with_its_formula(tmp_path):
    from snowlit import tr_pdf
    from snowlit.paragraphs import page_paragraphs
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 100), "The variance estimate uses the factor", fontsize=10)
    p.insert_text((260, 96), "m", fontsize=7, fontname="Symbol")            # an inline fraction m / (m - 1)
    p.draw_rect(pymupdf.Rect(259, 97.6, 268, 98.2), color=None, fill=0)
    p.insert_text((260, 104), "m-1", fontsize=7, fontname="Symbol")
    p.insert_text((272, 100), "for each of the mini-batches.", fontsize=10)
    f = tmp_path / "p.pdf"
    f.write_bytes(doc.tobytes())
    paras, _w, _h = page_paragraphs(f, 1)
    (para,) = paras
    assert len(para["runs"]) == 1 and "⟦1⟧" in para["marked"]
    doc = pymupdf.open(f)
    res = tr_pdf.set_page(doc, 0, paras, {"b0": "분산 추정에는 각 미니배치마다 인자 ⟦1⟧을 곱한다."})
    assert res["set"] == ["b0"]
    run = pymupdf.Rect(para["runs"][0]["rect"])
    assert run.contains(pymupdf.Rect(259, 97.6, 268, 98.2))                 # the bar is part of the formula
    old = [d["rect"] for d in doc[0].get_drawings() if d["rect"].intersects(pymupdf.Rect(259, 97.6, 268, 98.2))]
    drawn = [i for i in doc[0].get_image_info()] + doc[0].get_drawings()
    assert drawn and not any(abs(r.y0 - 97.6) < 0.3 and abs(r.x0 - 259) < 0.3 for r in old)


def test_a_glyph_outside_the_paragraphs_lost_to_redaction_is_drawn_back(tmp_path):
    from snowlit import tr_pdf
    from snowlit.paragraphs import page_paragraphs
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 100), "A first line of the paragraph about the method", fontsize=10)
    p.insert_text((72, 112), "and a second line of the same paragraph here.", fontsize=10)
    p.insert_text((200, 145), "W", fontsize=40)                # a big glyph whose font box reaches into the paragraph
    f = tmp_path / "p.pdf"
    f.write_bytes(doc.tobytes())
    paras, _w, _h = page_paragraphs(f, 1)
    doc = pymupdf.open(f)
    res = tr_pdf.set_page(doc, 0, [q for q in paras if q["text"].startswith("A first")],
                          {"b0": "방법에 대한 문단의 첫 줄과 같은 문단의 둘째 줄이다."})
    assert res["set"] == ["b0"] and res["redrawn"] == "W"
    pix = doc[0].get_pixmap(dpi=72, clip=pymupdf.Rect(200, 120, 240, 145))
    assert min(pix.samples) < 128                                            # "W" is drawn back


def test_the_reference_list_is_skipped_in_reading_order_up_to_the_appendix(tmp_path):
    from snowlit.paragraphs import page_paragraphs
    doc = pymupdf.open()
    p = doc.new_page()  # two columns; "References" starts low in the right column
    y = 600
    for line in ["Interestingly, our method bears similarity to the standardization layer",
                 "of an earlier work, though the two methods stem from different goals."]:
        p.insert_text((72, y), line, fontsize=10); y += 12
    p.insert_text((311, 500), "References", fontsize=12)
    p.insert_text((311, 530), "Bengio, Yoshua and Glorot, Xavier. Understanding the difficulty.", fontsize=9)
    q = doc.new_page()  # the list goes on, then an appendix
    q.insert_text((72, 100), "Duchi, John, Hazan, Elad, and Singer, Yoram. Adaptive subgradient methods.", fontsize=9)
    q.insert_text((311, 500), "Appendix", fontsize=12)
    q.insert_text((311, 530), "Figure 5 documents the changes that were made to the network architecture.", fontsize=10)
    f = tmp_path / "p.pdf"
    f.write_bytes(doc.tobytes())
    one = [x["text"] for x in page_paragraphs(f, 1)[0]]
    two = [x["text"] for x in page_paragraphs(f, 2)[0]]
    assert any(t.startswith("Interestingly") for t in one) and not any("Bengio" in t for t in one)
    assert not any("Duchi" in t for t in two) and any(t.startswith("Figure 5 documents") for t in two)


def test_table_rows_and_figure_labels_are_not_paragraphs(tmp_path):
    from snowlit.paragraphs import page_paragraphs
    doc = pymupdf.open()
    p = doc.new_page()
    y = 80
    for line in ["We first describe the overall design of the method and how its parts fit",
                 "together, then each part in turn, and finally how the parts are trained."]:
        p.insert_text((50, y), line, fontsize=10); y += 12
    p.insert_text((80, 140), "query", fontsize=7); p.insert_text((200, 140), "key", fontsize=7)    # a drawn figure
    p.draw_rect(pymupdf.Rect(70, 125, 260, 200))
    p.insert_text((90, 190), "Linear Quantizer", fontsize=9)
    p.insert_text((70, 215), "(a) Success plot of the tracker.", fontsize=9)
    p.insert_text((150, 205), "0 10 20 30 40 50 Location error threshold", fontsize=9)   # an axis of a drawn plot
    p.insert_text((50, 240), "Figure 2. Illustration of the proposed method and its two modules.", fontsize=9)
    for i, row in enumerate(["Method", "Params", "AUC"]):              # a table row: wide gaps between cells
        p.insert_text((50 + 90 * i, 300), row, fontsize=9)
    for i, row in enumerate(["Baseline", "Large", "Better"]):
        p.insert_text((50 + 90 * i, 312), row, fontsize=9)
    f = tmp_path / "p.pdf"
    f.write_bytes(doc.tobytes())
    texts = [x["text"] for x in page_paragraphs(f, 1)[0]]
    assert any(t.startswith("We first describe") for t in texts) and any(t.startswith("Figure 2.") for t in texts)
    assert any(t.startswith("(a) Success plot") for t in texts)               # a subcaption is translated
    assert not any(w in t for t in texts for w in ("query", "Linear Quantizer", "Method", "Baseline", "Location"))


def test_hidden_formula_source_squeezed_into_a_glyph_box_is_formula():
    from snowlit.paragraphs import _math_marks
    spans = [{"text": "where", "font": "Times-Roman", "size": 10, "bbox": (0, 0, 25, 10)},
             {"text": " \\boldsymbol {W}_q+\\boldsymbol {b}_q", "font": "Times-Roman", "size": 7,
              "bbox": (26, 0, 60, 10)}]
    assert _math_marks(spans, 10) == [False, True]


def test_spacing_accents_join_their_letters():
    from snowlit.paragraphs import _accents
    assert _accents("(G¨ulc¸ehre & Bengio, 2013)") == "(Gülçehre & Bengio, 2013)"
    assert _accents("Sch¨olkopf and Erd˝os") == "Schölkopf and Erdős"
    assert _accents("don´t `quote'") == "don´t `quote'"                 # no accented letter: unchanged


def test_the_formula_copy_holds_only_the_formula(tmp_path):
    from snowlit import tr_pdf
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 100), "a line above whose baseline runs through the formula box", fontsize=10)
    p.insert_text((150, 108), "abc", fontsize=10, fontname="Symbol")       # the formula: Greek letters
    p.draw_rect(pymupdf.Rect(150, 102, 170, 102.5), color=None, fill=0)     # and a bar over them
    p.insert_text((72, 140), "text far below the formula", fontsize=10)
    run = pymupdf.Rect(149, 98, 172, 110)              # tall: the line above's baseline (y=100) is inside it
    vec = tr_pdf._vector_copy(doc, 0, [run])
    shapes = vec[0].get_drawings()
    assert shapes and all(run.intersects(d["rect"]) or run.contains(d["rect"]) for d in shapes)
    # the line above is not in the copy, though its baseline crosses the box: only the formula's own glyphs
    pix = vec[0].get_pixmap(dpi=144, clip=pymupdf.Rect(150, 92, 172, 99.5))
    assert min(pix.samples) > 200


def test_svg_cut_keeps_images_defined_where_they_were_cut_away():
    from snowlit.tr_pdf import _svg_only
    png = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAACklEQVR4nGP4DwABAQEAsTj2"
           "FAAAAABJRU5ErkJggg==")
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="200" '
           'height="200" viewBox="0 0 200 200"><defs></defs>'
           f'<g transform="matrix(1,0,0,1,10,10)"><image id="image_1" width="1" height="1" '
           f'xlink:href="data:image/png;base64,{png}"/></g>'
           '<g transform="matrix(20,0,0,2,100,100)"><use xlink:href="#image_1" x="0" y="0" width="1" height="1"/>'
           '</g></svg>')
    out = _svg_only(svg, [pymupdf.Rect(95, 95, 130, 110)], [])
    assert 'id="image_1"' in out and out.count("<image") == 1 and "#image_1" in out
    page = pymupdf.open("pdf", pymupdf.open("svg", out.encode()).convert_to_pdf())[0]
    assert page.get_image_info()                       # the image is still drawn where it was used


def test_an_up_to_date_translated_pdf_does_no_page_work(client, monkeypatch):
    tc, pid, calls, server = client
    stream(tc, f"/api/papers/{pid}/stream/translate-blocks", {"page": 1})
    from snowlit.ai import features
    path, meta = features.translated_pdf(server.lib(), server.cfg(), pid)
    assert path.exists() and meta["pages"] == {"1": meta["pages"]["1"]}

    def no(*a, **k):
        raise AssertionError("paragraphs were read for an up-to-date file")
    monkeypatch.setattr(features, "page_paragraphs", no)
    assert features.translated_pdf(server.lib(), server.cfg(), pid)[0] == path


def test_a_page_translation_cut_at_the_output_limit_is_an_error_not_a_done_page(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    import httpx
    from fastapi.testclient import TestClient
    from snowlit import config, server
    from snowlit.ai import providers as P
    sent, stop = [], ["max_tokens"]

    def handler(req):
        sent.append(json.loads(req.content)["max_tokens"])
        events = [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "[b0] 문제 소개\n[b1] 프롬프트"}},
                  {"type": "message_delta", "delta": {"stop_reason": stop[0]}, "usage": {"output_tokens": 8000}}]
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text="".join(f"data: {json.dumps(e)}\n\n" for e in events))
    real = httpx.AsyncClient
    monkeypatch.setattr(P.httpx, "AsyncClient", lambda *a, **k: real(transport=httpx.MockTransport(handler)))
    server._state.clear()
    c = config.load()
    c["providers"]["api"] = {"type": "anthropic", "api_key": "k", "model": "m"}
    c["features"]["translate"] = "api"
    config.save(c)
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    pid = server.lib().create_paper({"title": "Segment Anything"}, two_paragraph_pdf())["id"]
    url = f"/api/papers/{pid}/stream/translate-blocks"
    last = json.loads(tc.post(url, json={"page": 1}).text.splitlines()[-1])
    assert last["t"] == "error" and "8000" in last["message"]   # said, not kept as a done page
    assert "items" not in tc.get(f"/api/papers/{pid}/blocks/1").json()
    assert tc.get(f"/api/papers/{pid}/translation").json()["done"] == []
    stop[0] = "end_turn"
    assert stream(tc, url, {"page": 1})["items"]["b1"] == "프롬프트"
    assert sent == [8000, 8000]
    server._state.clear()

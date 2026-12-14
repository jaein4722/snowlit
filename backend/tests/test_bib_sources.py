"""Bibliography lookup against responses recorded from the real services on 2026-11-30
(dblp SPARQL, Crossref, arXiv, and dblp.org's anti-bot page). See tests/fixtures/bib_live.json."""
import asyncio

import httpx
import pytest

from snowlit.bib import bib_store
from snowlit import service
from snowlit.bib.bibtex import parse_entry
from snowlit.bib.dblp import SourceUnavailable
from snowlit.bib.render import render
from snowlit.i18n import shown  # stored messages are keys and values
from snowlit.bib.resolver import Resolved, Resolver
from snowlit.storage import Library
from tests.dblp_fake import FakeDblp, client, replay

CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True, "jev": {"enabled": False}}
CHALLENGE = httpx.Response(202, text="<!doctype html><html><head><title>Making sure you&#39;re not a bot!</title>",
                           headers={"content-type": "text/html; charset=utf-8"})


def run(c):
    return asyncio.run(c)


def resolve(**kw):
    async def go():
        async with replay() as c:
            r = Resolver(c)
            return await r.resolve(**kw), r
    return run(go())


def test_attention_resolves_to_neurips_2017():
    res, r = resolve(title="Attention Is All You Need", arxiv_id="1706.03762")
    assert res.status == "dblp" and not res.is_preprint and r.notes == []
    assert res.source_url == "https://dblp.org/rec/conf/nips/VaswaniSPUJGKP17"
    rec = res.record
    assert rec["authors"][:2] == ["Ashish Vaswani", "Noam Shazeer"] and len(rec["authors"]) == 8
    assert rec["pages"] == "5998-6008" and rec["year"] == "2017"
    assert rec["booktitle"].startswith("Advances in Neural Information Processing Systems 30")
    assert render(rec, "vaswani2017attention") == (  # Standard: no DOI exists, so the landing URL stays
        "@inproceedings{vaswani2017attention,\n"
        "  title     = {Attention is All you Need},\n"
        "  author    = {Ashish Vaswani and Noam Shazeer and Niki Parmar and Jakob Uszkoreit and Llion Jones and "
        "Aidan N. Gomez and Lukasz Kaiser and Illia Polosukhin},\n"
        "  booktitle = {Advances in Neural Information Processing Systems 30: Annual Conference on Neural "
        "Information Processing Systems 2017, December 4-9, 2017, Long Beach, CA, USA},\n"
        "  year      = {2017},\n"
        "  pages     = {5998--6008},\n"
        "  url       = {https://proceedings.neurips.cc/paper/2017/hash/3f5ee243547dee91fbd053c1c4a845aa-Abstract.html}\n"
        "}")


def test_sam2_resolves_to_iclr_2025():
    res, _ = resolve(title="SAM 2: Segment Anything in Images and Videos", arxiv_id="2408.00714")
    assert res.status == "dblp" and not res.is_preprint
    assert res.record["booktitle"].startswith("The Thirteenth International Conference on Learning Representations")
    assert len(res.record["authors"]) == 18 and "Roman Rädle" in res.record["authors"]


def test_mitracker_by_doi_and_homonym_suffixes_removed():
    res, _ = resolve(title="MITracker: Multi-View Integration for Visual Object Tracking", arxiv_id="2502.20111",
                     doi="10.1109/CVPR52734.2025.02531")
    assert res.source_url.endswith("conf/cvpr/XuZJLSWHW0YW25") and res.record["doi"] == "10.1109/CVPR52734.2025.02531"
    assert "Jiaming Li" in res.record["authors"] and not any(a[-1].isdigit() for a in res.record["authors"])
    e = parse_entry(render(res.record, "k"))
    assert e.fields["pages"] == "27176--27185" and e.fields["booktitle"].startswith("IEEE/CVF Conference")


def test_conference_first_and_alternates(tmp_path):
    res, _ = resolve(title="Spatial Pyramid Pooling in Deep Convolutional Networks for Visual Recognition",
                     arxiv_id="1406.4729")
    assert res.source_url.endswith("conf/eccv/HeZR014")
    assert [a["key"] for a in res.alternates] == ["journals/pami/HeZR015"]
    L = Library(tmp_path)
    p = L.create_paper({"title": "SPP"}, None)
    service.apply_resolved(L, CFG, p, res); L.save_meta(p)
    key = p["bib"]["key"]
    async def switch():
        async with replay() as c:
            return await service.apply_dblp_key(L, CFG, p["id"], "journals/pami/HeZR015", client=c)
    m = run(switch())
    e = parse_entry(m["bib"]["raw"])
    assert e.type == "article" and e.fields["journal"] == "IEEE Trans. Pattern Anal. Mach. Intell."
    assert e.fields["volume"] == "37" and e.fields["number"] == "9" and m["bib"]["key"] == key
    assert [a["key"] for a in m["bib"]["alternates"]] == ["conf/eccv/HeZR014"]  # can switch back


def test_doi_outside_dblp_uses_crossref():
    res, _ = resolve(doi="10.1103/PhysRevLett.116.061102")
    assert res.status == "doi" and res.record["type"] == "article"
    assert res.record["journal"] == "Physical Review Letters" and res.record["volume"] == "116"


def test_dblp_wall_falls_back_to_arxiv_and_never_stores_the_page(tmp_path):
    async def go():
        async with replay(overrides={"sparql.dblp.org": CHALLENGE}) as c:
            r = Resolver(c)
            return await r.resolve(title="SAM 2: Segment Anything in Images and Videos", arxiv_id="2408.00714"), r
    res, r = run(go())
    assert res.status == "arxiv" and res.is_preprint
    assert any("HTTP 202" in n for n in r.notes)
    L = Library(tmp_path)
    p = L.create_paper({"title": "SAM 2"}, None)
    service.apply_resolved(L, CFG, p, res, r.notes)
    assert "not a bot" not in p["bib"]["raw"] and p["bib"]["raw"].startswith("@misc{ravi2024sam,")
    assert "eprint" in p["bib"]["raw"] and "HTTP 202" in shown(p["bib"]["lookup_error"])


def test_everything_down_reports_why(tmp_path):
    def boom(req):
        raise httpx.ConnectError("offline", request=req)
    L = Library(tmp_path)
    p = L.create_paper({"title": "Attention Is All You Need", "arxiv_id": "1706.03762"}, None)
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as c:
            return await service.resolve_bib(L, CFG, p["id"], client=c)
    m = run(go())
    assert m["bib"]["status"] == "unresolved" and m["bib"]["checked_at"] > 0
    assert "DBLP 연결 실패" in shown(m["bib"]["lookup_error"]) and "arXiv 연결 실패" in shown(m["bib"]["lookup_error"])


def test_upgrade_check_unavailable_is_not_no(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "SAM 2: Segment Anything in Images and Videos"}, None)
    bib_store._apply(L, CFG, p, "@misc{x, title={SAM 2}}", "arxiv", is_preprint=True)
    async def go():
        async with client(FakeDblp(down=True)) as c:
            return await service.check_upgrade(L, CFG, p["id"], client=c)
    m = run(go())
    pub = m["bib"]["published"]  # no arXiv id or DOI here: only dblp was asked, and it couldn't be
    assert pub["status"] == "failed" and pub["target"] is None
    assert [(s["source"], s["answer"]) for s in pub["sources"]] == [("dblp", "failed")]
    assert "HTTP 202" in shown(pub["sources"][0]["lookup_error"])
    with pytest.raises(SourceUnavailable):
        async def direct():
            async with client(FakeDblp(down=True)) as c:
                return await Resolver(c).find_published("SAM 2")
        run(direct())


def test_field_options_and_rerender_on_settings(tmp_path, monkeypatch):
    res, _ = resolve(title="MITracker: Multi-View Integration for Visual Object Tracking", arxiv_id="2502.20111",
                     doi="10.1109/CVPR52734.2025.02531")
    bare = parse_entry(render(res.record, "k", "custom", []))
    assert set(bare.fields) == {"author", "title", "booktitle", "year"}
    full = parse_entry(render(res.record, "k", "custom", ["pages", "volume", "doi", "publisher", "url"]))
    assert {"pages", "doi", "publisher", "url"} <= set(full.fields)

    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    L = server.lib()
    p = L.create_paper({"title": "MITracker"}, None)
    service.apply_resolved(L, server.cfg(), p, res); L.save_meta(p)
    assert "doi" in parse_entry(L.get(p["id"])["bib"]["raw"]).fields
    manual = L.create_paper({"title": "m"}, None)
    bib_store._apply(L, server.cfg(), manual, "@misc{mine, title={Mine}, doi={10.1/x}}", "manual"); L.save_meta(manual)
    tc = TestClient(server.app, base_url="http://localhost")
    s = tc.get("/api/settings").json()
    s["bib_preset"] = "compact"  # venue + pages identify it: Compact drops the DOI
    tc.put("/api/settings", json=s)
    after = L.get(p["id"])["bib"]
    assert "doi" not in parse_entry(after["raw"]).fields and after["key"] == p["bib"]["key"]
    ext = tc.get(f"/api/papers/{p['id']}/bib.txt", params={"preset": "extended"}).text
    assert "publisher" in parse_entry(ext).fields and L.get(p["id"])["bib"]["raw"] == after["raw"]  # not saved
    assert "doi" in L.get(manual["id"])["bib"]["raw"]  # pasted entries are never rewritten
    server._state.clear()


# ---------------- guards (synthetic dblp) ----------------
PUB = {"title": "Segment Anything", "type": "Inproceedings", "year": "2023", "venue": "ICCV",
       "authors": ["Alexander Kirillov", "Eric Mintun"], "procTitle": "ICCV 2023"}


def _resolved_paper(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "Segment Anything", "authors": ["Alexander Kirillov"], "arxiv_id": "2304.02643"}, None)
    m = run(service.resolve_bib(L, CFG, p["id"], client=client(FakeDblp({"conf/iccv/K23": PUB}))))
    assert m["bib"]["status"] == "dblp" and not m["bib"]["is_preprint"]
    return L, m


def test_outage_never_downgrades_a_published_entry(tmp_path):
    from tests.test_core import ARXIV_ATOM
    L, m = _resolved_paper(tmp_path)
    raw = m["bib"]["raw"]
    m2 = run(service.resolve_bib(L, CFG, m["id"], client=client(FakeDblp(down=True), {"export.arxiv.org": ARXIV_ATOM})))
    assert m2["bib"]["raw"] == raw and m2["bib"]["status"] == "dblp"
    assert "HTTP 202" in shown(m2["bib"]["lookup_error"]) and "기존 항목" in shown(m2["bib"]["lookup_error"])


def test_incomplete_record_is_reported_not_silent(tmp_path):
    L, m = _resolved_paper(tmp_path)
    raw = m["bib"]["raw"]
    broken = {**PUB, "type": "Article", "venue": "", "procTitle": ""}  # @article without a journal fails validation
    m2 = run(service.resolve_bib(L, CFG, m["id"], client=client(FakeDblp({"conf/iccv/K23": broken}))))
    assert m2["bib"]["raw"] == raw and "불완전" in shown(m2["bib"]["lookup_error"])


def test_same_title_other_authors_is_not_picked():
    other = {**PUB, "title": "Deep Learning", "authors": ["Somebody Else"]}
    mine = {**PUB, "title": "Deep Learning", "type": "Article", "journal": "Nature", "authors": ["Yann LeCun", "Yoshua Bengio"]}
    f = FakeDblp({"conf/x/Else20": other, "journals/nature/LeCunBH15": mine})
    res = run(Resolver(client(f)).resolve(title="Deep learning", authors=["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"]))
    assert res.source_url.endswith("journals/nature/LeCunBH15") and res.alternates == []
    r = Resolver(client(FakeDblp({"conf/x/Else20": other})))
    assert run(r.resolve(title="Deep learning", authors=["Yann LeCun"])) is None
    assert r.candidate["reason"] == "author_mismatch"
    # no author list and ties by different people: don't guess
    assert run(Resolver(client(f)).resolve(title="Deep learning")) is None


def test_informal_non_corr_is_a_preprint():
    f = FakeDblp({"journals/tbd/X24": {**PUB, "type": "Article", "journal": "TechRxiv", "informal": True}})
    res = run(Resolver(client(f)).resolve(title="Segment Anything", authors=["Alexander Kirillov"]))
    assert res.status == "dblp" and res.is_preprint


def test_dblp_key_is_validated(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    with pytest.raises(ValueError, match="dblp 키"):
        run(service.apply_dblp_key(L, CFG, p["id"], "x> } . ?s ?p ?o", client=client(FakeDblp({}))))


def test_escaping_text_but_not_identifiers():
    out = parse_entry(render({"type": "misc", "title": "R&D for x_1 in $a_b$", "authors": ["A B"], "year": "2020",
                              "url": "https://e.com/?a=1&b=2#f", "doi": "10.1/a_b"}, "k", "custom", ["url", "doi"]))
    assert out.fields["title"] == r"R\&D for x\_1 in $a_b$"
    assert out.fields["url"] == "https://e.com/?a=1&b=2#f" and out.fields["doi"] == "10.1/a_b"


# ---------------- presets: golden outputs (docs/CITATION_ENGINE.md §7) ----------------
def _rec(**kw):
    res, _ = resolve(**kw)
    return res.record


def test_presets_golden_cvpr():
    rec = _rec(title="MITracker: Multi-View Integration for Visual Object Tracking", arxiv_id="2502.20111",
               doi="10.1109/CVPR52734.2025.02531")
    head = ("@inproceedings{xu2025mitracker,\n"
            "  title     = {MITracker: Multi-View Integration for Visual Object Tracking},\n"
            "  author    = {Mengjie Xu and Yitao Zhu and Haotian Jiang and Jiaming Li and Zhenrong Shen and Sheng Wang "
            "and Haolin Huang and Xinyu Wang and Han Zhang and Qing Yang and Qian Wang},\n"
            "  booktitle = {IEEE/CVF Conference on Computer Vision and Pattern Recognition, CVPR 2025, Nashville, TN, "
            "USA, June 11-15, 2025},\n"
            "  year      = {2025},\n"
            "  pages     = {27176--27185}")
    assert render(rec, "xu2025mitracker", "compact") == head + "\n}"
    assert render(rec, "xu2025mitracker", "standard") == head + ",\n  doi       = {10.1109/CVPR52734.2025.02531}\n}"
    ext = parse_entry(render(rec, "xu2025mitracker", "extended"))
    assert ext.fields["url"].startswith("https://openaccess.thecvf.com/") and ext.fields["isbn"].startswith("979")
    assert ext.fields["publisher"] == "Computer Vision Foundation / IEEE"
    assert list(ext.fields)[:4] == ["title", "author", "booktitle", "year"]  # same order in every preset


def test_presets_lncs_series_and_accents():
    rec = _rec(title="Spatial Pyramid Pooling in Deep Convolutional Networks for Visual Recognition", arxiv_id="1406.4729")
    std = parse_entry(render(rec, "he2014spatial", "standard"))
    assert std.fields["series"] == "Lecture Notes in Computer Science" and std.fields["volume"] == "8691"
    assert "editor" not in std.fields
    ext = parse_entry(render(rec, "he2014spatial", "extended"))
    assert ext.fields["editor"].startswith("David J. Fleet and Tom{\\'a}s Pajdla")  # Tomás -> Classic BibTeX accent
    utf = parse_entry(render(rec, "he2014spatial", "extended", unicode="utf8"))
    assert "Tomás Pajdla" in utf.fields["editor"]


def test_preprint_follows_arxiv_export_form():
    from snowlit.bib.render import latexify
    rec = {"type": "misc", "title": "Some Preprint", "authors": ["Roman Rädle", "Chloé Rolland", "José Ñúñez"],
           "year": "2024", "eprint": "2408.00714", "primaryclass": "cs.CV", "url": "https://arxiv.org/abs/2408.00714"}
    out = render(rec, "k", "compact")
    e = parse_entry(out)
    assert e.type == "misc" and e.fields["eprint"] == "2408.00714" and e.fields["archiveprefix"] == "arXiv"
    assert e.fields["howpublished"] == "arXiv preprint arXiv:2408.00714"  # classic styles ignore eprint
    assert "archivePrefix = {arXiv}" in out and "primaryClass  = {cs.CV}" in out
    assert e.fields["author"] == "Roman R{\\\"a}dle and Chlo{\\'e} Rolland and Jos{\\'e} {\\~N}{\\'u}{\\~n}ez"
    assert latexify("Çağ İz ł")[0] == "{\\c{C}}a{\\u{g}} {\\.I}z {\\l}" and latexify("中")[1] == ["中"]


def test_author_lists_must_agree():
    ours = ["Ann Alpha", "Ben Beta", "Cat Gamma", "Dan Delta"]
    grown = {**PUB, "title": "A Paper", "authors": ["Ann Alpha", "Ben Beta", "Xi Extra", "Yo Extra", "Zed Extra"]}
    other = {**PUB, "title": "A Paper", "authors": ["Ann Alpha", "Xi Other", "Yo Other", "Zed Other"]}
    ok = run(Resolver(client(FakeDblp({"conf/a/G": grown}))).resolve(title="A Paper", authors=ours))
    assert ok and ok.source_url.endswith("conf/a/G")  # authors added in the published version: still the same paper
    r = Resolver(client(FakeDblp({"conf/a/O": other})))
    assert run(r.resolve(title="A Paper", authors=ours)) is None  # same first author only: not enough
    assert r.candidate["reason"] == "author_mismatch"


# ---------------- review findings (2026-11-30) ----------------
def test_latex_mode_keeps_display_fields_key_and_reresolve(tmp_path):
    """#1: LaTeX escaping must not leak into titles/authors/keys, and re-resolve must still match."""
    rec = {**PUB, "title": "Łódź Street Scenes", "authors": ["Alberto García", "Jan Weiß"]}
    f = FakeDblp({"conf/x/G20": rec})
    L = Library(tmp_path)
    p = L.create_paper({"title": "Łódź Street Scenes", "authors": ["Alberto García", "Jan Weiß"]}, None)
    m = run(service.resolve_bib(L, CFG, p["id"], client=client(f)))
    assert m["bib"]["key"] == "garcia2023lodz"
    assert m["authors"] == ["Alberto García", "Jan Weiß"] and m["title"] == "Łódź Street Scenes"
    assert r"Garc{\'{\i}}a" in m["bib"]["raw"] and r"Wei{\ss}" in m["bib"]["raw"]
    m2 = run(service.resolve_bib(L, CFG, p["id"], client=client(f)))  # authors now come from the stored meta
    assert m2["bib"]["status"] == "dblp" and m2["bib"]["key"] == "garcia2023lodz" and not m2["bib"].get("candidate")
    from snowlit.bib.bibtex import strip_latex
    assert strip_latex(r"Garc{\'{\i}}a Wei{\ss} {\L}ukasz Bj{\o}rn") == "García Weiß Łukasz Bjørn"


def test_latex_text_is_shown_as_unicode():
    """A pasted or imported entry's title and authors are shown with their accents, not folded to ASCII."""
    from snowlit.bib.bibtex import norm_title, strip_latex
    cases = {r'{\"U}ber eine kleine Arbeit in {K}{\"o}ln': "Über eine kleine Arbeit in Köln",
             r'M{\"u}ller, J\"urgen': "Müller, Jürgen", r"Erd\H{o}s and Garc\'\i a": "Erdős and García",
             r"Nguy\~{\^{e}}n Vi{\d{\^{e}}}t": "Nguyễn Việt", r"\c{C}a\u{g}lar \v{S}koda \aa{}ngstr\"om": "Çağlar Škoda ångström",
             r"Vision \& Language: 50\% of \emph{All}": "Vision & Language: 50% of All", "J.~Smith": "J. Smith",
             r"{BERT}: Pre-training \url{x}": "BERT: Pre-training x"}
    for tex, text in cases.items():
        assert strip_latex(tex) == text, tex
    assert norm_title(r'{\"U}ber K{\"o}ln Wei{\ss}') == "uberkolnweiss"  # lookups still compare folded text
    assert norm_title(r"{\j}ournal of {\L}{\'o}d{\'z}") == "journaloflodz"


def test_repeated_surnames_still_agree():
    """#2: Kim, Kim, Lee... compare as multisets."""
    names = ["Jin Kim", "Min Kim", "Soo Lee", "Hyun Kim", "Woo Kim"]
    f = FakeDblp({"conf/k/K24": {**PUB, "title": "A Korean Paper", "authors": names}})
    res = run(Resolver(client(f)).resolve(title="A Korean Paper", authors=names))
    assert res and res.source_url.endswith("conf/k/K24")


def test_stacked_accents_nfd_and_dot_below():
    """#3 #5 and the dot-below part of #4."""
    from snowlit.bib.render import latexify
    assert latexify("Nguyễn Trần")[0] == r"Nguy{\~{\^{e}}}n Tr{\`{\^{a}}}n"
    assert latexify("Rädle") == (r'R{\"a}dle', [])          # decomposed input
    assert latexify("ạ")[0] == r"{\d{a}}" and latexify("ặ")[0] == r"{\d{\u{a}}}" and latexify("Đ") == ("Đ", ["Đ"])


def test_unconvertible_characters_are_reported(tmp_path):
    """#4: characters with no Classic BibTeX form are stored as warnings, not silently kept."""
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    rec = {**PUB, "title": "Đổi Mới and 深度学习", "authors": ["Đặng Văn A"]}
    res = run(Resolver(client(FakeDblp({"conf/v/V1": rec}))).resolve(title=rec["title"]))
    service.apply_resolved(L, CFG, p, res)
    assert set(p["bib"]["render_warnings"]) >= {"Đ", "深", "度"}


def test_acronyms_with_accented_capitals_stay_protected():
    """#6: protect on the Unicode title, then escape."""
    out = parse_entry(render({"type": "misc", "title": "ÉCOLE and ÖNet", "authors": ["A B"], "year": "2020"},
                             "k", protect=True))
    assert out.fields["title"] == r"{{\'E}COLE} and {{\"O}Net}"


def test_lncs_volume_never_without_series_and_compact_locators():
    """#7 #8"""
    lncs = {**PUB, "booktitle": "ECCV 2014", "pages": "346-361", "series": "Lecture Notes in Computer Science",
            "volume": "8691"}
    c = parse_entry(render(lncs, "k", "compact"))
    assert c.fields["volume"] == "8691" and c.fields["series"] == "Lecture Notes in Computer Science"
    cust = parse_entry(render(lncs, "k", "custom", ["volume"]))
    assert "series" in cust.fields
    posted = {"type": "misc", "title": "A bioRxiv preprint", "authors": ["A B"], "year": "2024", "doi": "10.1101/x"}
    assert parse_entry(render(posted, "k", "compact")).fields["doi"] == "10.1101/x"
    book = {"type": "book", "title": "Deep Learning", "authors": ["Ian Goodfellow"], "year": "2016", "publisher": "MIT Press"}
    assert parse_entry(render(book, "k", "compact")).fields["publisher"] == "MIT Press"


def test_unbalanced_braces_keep_accent_commands():
    """#9"""
    out = parse_entry(render({"type": "misc", "title": "Façade {x", "authors": ["A B"], "year": "2020"}, "k"))
    assert out.fields["title"] == r"Fa{\c{c}}ade x"


def test_old_custom_field_list_migrates_to_custom_preset(tmp_path, monkeypatch):
    """#10"""
    import json as _json
    from snowlit import config
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "c.json"))
    (tmp_path / "c.json").write_text(_json.dumps({"bib_fields": ["pages", "volume"]}), encoding="utf-8")
    c = config.load()
    assert c["bib_preset"] == "custom" and c["bib_fields"] == ["pages", "volume"]
    (tmp_path / "c.json").write_text(_json.dumps({"bib_fields": ["pages", "volume", "doi", "url"]}), encoding="utf-8")
    assert config.load()["bib_preset"] == "standard"


def test_iclr_under_a_corr_key_is_published():
    """dblp files some early ICLR papers under journals/corr/ keys but types them Inproceedings/ICLR."""
    rec = {**PUB, "title": "Neural Machine Translation by Jointly Learning to Align and Translate", "venue": "ICLR",
           "authors": ["Dzmitry Bahdanau", "Kyunghyun Cho", "Yoshua Bengio"],
           "procTitle": "3rd International Conference on Learning Representations, ICLR 2015"}
    res = run(Resolver(client(FakeDblp({"journals/corr/BahdanauCB14": rec}))).resolve(
        title=rec["title"], authors=rec["authors"]))
    assert res.status == "dblp" and not res.is_preprint and res.record["booktitle"].startswith("3rd International")


def test_theses_from_crossref():
    """Crossref records for two theses, recorded live on 2026-12-01 (reference lists trimmed)."""
    from snowlit.bib.resolver import _thesis_type

    async def go(doi):
        async with replay("crossref_theses.json") as c:
            return await Resolver(c).crossref_record(doi)
    phd = run(go("10.70675/42b047f5ze4c0z4685zb43az56bb33196d6b"))   # degree "PhD", empty "issued", date in "approved"
    assert phd["type"] == "phdthesis" and phd["school"] == "Sorbonne université" and phd["year"] == "2023"
    assert "publisher" not in phd  # the DOI registrant (ABES) is not the school
    out = render(phd, "dupont2023deep")
    assert out.startswith("@phdthesis{dupont2023deep,") and "school = {Sorbonne universit{\\'e}}" in out
    bib_store.validate_entry(parse_entry(out))
    unknown = run(go("10.32657/10356/155046"))  # no degree given: say "thesis", don't guess PhD or master's
    assert unknown["type"] == "misc" and unknown["year"] == "2022"
    assert unknown["howpublished"] == "Thesis, Nanyang Technological University"
    assert "howpublished = {Thesis, Nanyang Technological University}" in render(unknown, "mei2022geometry")
    assert [_thesis_type(d) for d in (["MSc"], "Master of Science", ["M.S."], "Dr. rer. nat.", None, ["Habilitation"])] == \
        ["mastersthesis", "mastersthesis", "mastersthesis", "phdthesis", "misc", "misc"]


UNET = {"type": "inproceedings", "title": "U-Net: Convolutional Networks for Biomedical Image Segmentation",
        "authors": ["Olaf Ronneberger", "Philipp Fischer", "Thomas Brox"], "year": "2015",
        "booktitle": "MICCAI 2015", "pages": "234--241", "doi": "10.1007/978-3-319-24574-4_28", "source": "dblp"}
UNET_ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>U-Net: Convolutional Networks for Biomedical
Image Segmentation</title><summary>s</summary><published>2015-05-18T00:00:00Z</published>
<author><name>Olaf Ronneberger</name></author></entry></feed>"""


def test_arxiv_import_of_a_paper_already_imported_by_doi_is_merged(tmp_path, monkeypatch):
    """Seen live: U-Net imported by DOI, then by arXiv id, became two papers (the second keyed ...unetb)."""
    from tests.test_core import make_pdf
    lib = Library(tmp_path)
    old = lib.create_paper({"title": UNET["title"], "doi": UNET["doi"]}, None)
    bib_store.apply_resolved(lib, CFG, old, service.Resolved(UNET, "dblp", "https://dblp.org/rec/conf/miccai/RonnebergerFB15"))

    async def fake_resolve(lib, cfg, pid, client=None):  # what dblp answered live for the arXiv id
        bib_store.apply_resolved(lib, cfg, lib.get(pid), service.Resolved(UNET, "dblp", "https://dblp.org/rec/conf/miccai/RonnebergerFB15"))
        return lib.get(pid)
    monkeypatch.setattr(service, "resolve_bib", fake_resolve)
    pdf = make_pdf("U-Net")
    c = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, text=UNET_ATOM)
                                                        if "export.arxiv.org" in str(req.url) else httpx.Response(200, content=pdf)))
    r = run(service.import_query(lib, CFG, "1505.04597", client=c))
    assert r["duplicate"] and r["id"] == old["id"] and [p["id"] for p in lib.papers()] == [old["id"]]
    kept = lib.get(old["id"])
    assert kept["arxiv_id"] == "1505.04597" and kept["has_pdf"] and kept["bib"]["key"] == old["bib"]["key"]
    assert [v["status"] for v in kept["bib"]["versions"]] == ["arxiv"]        # the arXiv record is kept with it


def test_crossref_title_search_failure_is_reported():
    """A Crossref outage during the title search used to end as a plain "not found"."""
    res, r = resolve(title="A title that dblp does not have at all for this test")  # no recording: dblp answers 599
    assert res is None and r.notes
    async def go():
        over = {"api.crossref.org/works?": httpx.Response(503, text="busy"), "sparql": httpx.Response(
            200, json={"head": {"vars": []}, "results": {"bindings": []}}, headers={"content-type": "application/sparql-results+json"})}
        async with replay(overrides=over) as c:
            rr = Resolver(c)
            return await rr.resolve(title="A title that dblp does not have at all for this test"), rr
    res, r = run(go())
    assert res is None and any("Crossref" in n and "503" in n for n in r.notes), r.notes


def test_title_match_with_another_doi_is_not_taken():
    """Roadmap 3: the paper's DOI is the journal version; a title search finds the conference version."""
    conf = {"title": "Segment Anything", "type": "Inproceedings", "year": "2023", "venue": "ICCV",
            "authors": ["Alexander Kirillov"], "doi": "10.1109/ICCV.2023.1", "procTitle": "ICCV 2023"}
    journal = {"message": {"type": "journal-article", "title": ["Segment Anything"], "DOI": "10.1109/TPAMI.2025.9",
                           "container-title": ["TPAMI"], "author": [{"given": "Alexander", "family": "Kirillov"}],
                           "issued": {"date-parts": [[2025]]}}}
    async def go():
        from tests.dblp_fake import client as dc
        r = Resolver(dc(FakeDblp({"conf/iccv/K23": conf}), {"api.crossref.org/works/10.1109/TPAMI.2025.9": journal}))
        return await r.resolve(title="Segment Anything", doi="10.1109/TPAMI.2025.9"), r
    res, r = run(go())
    assert res.status == "doi" and res.record["doi"] == "10.1109/TPAMI.2025.9"   # the paper's own DOI record
    assert r.candidate["reason"] == "id_mismatch" and any("10.1109/ICCV.2023.1" in n for n in r.notes)


def test_dblp_and_crossref_disagreement_is_shown_not_written(tmp_path):
    """Roadmap 8: dblp and the DOI registration disagree on pages; the user sees both, the entry stays dblp's."""
    rec = {"title": "Deep Residual Learning for Image Recognition", "type": "Inproceedings", "year": "2016", "venue": "CVPR",
           "authors": ["Kaiming He"], "doi": "10.1109/CVPR.2016.90", "pages": "770-778", "procTitle": "CVPR 2016"}
    xref = {"message": {"type": "proceedings-article", "title": ["Deep Residual Learning for Image Recognition"],
                        "DOI": "10.1109/CVPR.2016.90", "page": "770-779", "container-title": ["CVPR"],
                        "author": [{"given": "Kaiming", "family": "He"}], "issued": {"date-parts": [[2016]]}}}
    from tests.dblp_fake import client as dc
    lib = Library(tmp_path)
    meta = lib.create_paper({"title": rec["title"], "doi": rec["doi"]}, None)
    c = dc(FakeDblp({"conf/cvpr/HeZRS16": rec}), {"api.crossref.org/works/10.1109/CVPR.2016.90": xref})
    m = run(service.resolve_bib(lib, CFG, meta["id"], c))
    assert m["bib"]["status"] == "dblp" and "770--778" in m["bib"]["raw"]
    assert m["bib"]["source_diff"] == [{"field": "pages", "dblp": "770-778", "crossref": "770-779"}]
    down = dc(FakeDblp({"conf/cvpr/HeZRS16": rec}), {"api.crossref.org/works/": (503, "busy")})
    assert run(service.resolve_bib(lib, CFG, meta["id"], down))["bib"]["source_diff"] is None   # couldn't ask
    gone = dc(FakeDblp({"conf/cvpr/HeZRS16": rec}), {"api.crossref.org/works/": (404, {"status": "not found"})})
    assert run(service.resolve_bib(lib, CFG, meta["id"], gone))["bib"]["source_diff"] == []    # not in Crossref
    arx = Resolved({**rec, "doi": "10.48550/arXiv.1409.1556"}, "dblp", "x")
    assert run(service._crossref_diff(arx, down)) == []                       # arXiv DOIs: DataCite, not Crossref

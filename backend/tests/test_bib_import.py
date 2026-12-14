"""Roadmap 14: import a .bib the user already cites from, preview what it would do, then apply it."""
import asyncio
import json

import httpx
import pytest

from snowlit import service
from snowlit.bib import bib_import as bi
from snowlit.bib import bib_store, pacing
from snowlit.bib.bibtex import parse_entry
from snowlit.bib.resolver import Resolved
from snowlit.i18n import shown, t as tr
from snowlit.storage import Library
from tests.dblp_fake import FakeDblp

CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True, "jev": {"enabled": False}}

TRICKY = r"""
This text outside entries is a comment for BibTeX.
% @article{commentedout, title={Not an entry}}
@string{iccv = "IEEE/CVF International Conference on Computer Vision"}
@String(pami = {IEEE Trans. Pattern Anal. Mach. Intell.})
@comment{ignore {nested} braces}
@preamble{"\newcommand{\noop}[1]{}"}

@inproceedings{kirillov2023sam,
  title     = {Segment {Anything}},
  author    = {Kirillov, Alexander and Mintun, Eric and Garc{\'\i}a, Jos{\'e}},
  booktitle = iccv # " (ICCV)",
  year      = 2023,
  month     = oct,
  mynote    = {custom {field} kept},
}

@article(he2016,
  title = "Deep Residual {L}earning for {I}mage {R}ecognition",
  author = "He, Kaiming and Zhang, Xiangyu",
  journal = pami, year = {2016}, doi = {10.1109/CVPR.2016.90})

@inproceedings{child, title = {A Child Paper}, author = {Doe, Jane}, crossref = {parent}, pages = {1--2}}
@proceedings{parent, title = {Proceedings of Things}, year = {2020}, publisher = {ACM}}
@misc{broken, title = {never closed
@misc{nokey}
"""


def run(coro):
    return asyncio.run(coro)


async def collect(gen):
    events = [ev async for ev in gen]
    assert events[-1]["t"] == "done", events[-1]
    return events


# ---------------- parsing ----------------
def test_every_block_is_a_row_and_the_text_is_kept_byte_for_byte():
    f = bi.parse_file(TRICKY)
    assert [b.key or b.error for b in f.blocks] == ["kirillov2023sam", "he2016", "child", "parent", "unbalanced",
                                                     "no_key"]
    assert f.preambles == 1 and f.comments == 1 and set(f.strings) == {"iccv", "pami"}
    for b in f.entries:
        assert b.raw in TRICKY  # verbatim
    sam, he, child, parent = f.entries
    # macros expanded for matching; month macros kept; LaTeX escapes and case braces untouched
    assert sam.fields["booktitle"] == "IEEE/CVF International Conference on Computer Vision (ICCV)"
    assert sam.fields["month"] == "oct" and sam.fields["title"] == "Segment {Anything}"
    assert "Garc{\\'\\i}a" in sam.fields["author"] and sam.fields["mynote"] == "custom {field} kept"
    assert he.fields["journal"] == "IEEE Trans. Pattern Anal. Mach. Intell."
    # crossref: the child inherits what it lacks; a parent's title becomes the child's booktitle
    assert child.fields["booktitle"] == "Proceedings of Things" and child.fields["year"] == "2020"
    assert parent.crossref_parent and not child.crossref_parent


def test_stored_copy_is_self_contained_and_otherwise_unchanged():
    sam, he, child, _ = bi.parse_file(TRICKY).entries
    s = parse_entry(sam.standalone)
    assert s.key == "kirillov2023sam" and s.fields["booktitle"] == "IEEE/CVF International Conference on Computer Vision (ICCV)"
    assert "month     = oct," in sam.standalone and "mynote    = {custom {field} kept}" in sam.standalone
    assert "title     = {Segment {Anything}}" in sam.standalone and "Garc{\\'\\i}a" in sam.standalone
    assert "journal = {IEEE Trans. Pattern Anal. Mach. Intell.}" in he.standalone
    assert he.standalone.startswith("@article(he2016,") and '"Deep Residual {L}earning' in he.standalone
    c = parse_entry(child.standalone)
    assert "crossref" not in c.fields and c.fields["booktitle"] == "Proceedings of Things"
    assert c.fields["pages"] == "1--2" and c.fields["publisher"] == "ACM"
    plain = bi.parse_file("@misc{x, title = {Plain}, year = {2020}}").entries[0]
    assert plain.standalone == plain.raw


def test_undefined_macro_is_reported_not_guessed():
    b = bi.parse_file("@article{x, title={T}, journal = jmlr, year=2020}").entries[0]
    assert b.undefined == ["jmlr"] and b.fields["journal"] == "jmlr" and b.standalone == b.raw


def test_arxiv_id_only_where_a_field_says_arxiv():
    assert bi.arxiv_id({"eprint": "2304.02643v2", "archiveprefix": "arXiv"}) == "2304.02643"
    assert bi.arxiv_id({"eprint": "cs/0112017"}) == "cs/0112017"
    assert bi.arxiv_id({"url": "https://arxiv.org/abs/2304.02643v1"}) == "2304.02643"
    assert bi.arxiv_id({"journal": "arXiv preprint arXiv:2304.02643"}) == "2304.02643"
    assert bi.arxiv_id({"journal": "CoRR", "volume": "abs/2304.02643"}) == "2304.02643"
    assert bi.arxiv_id({"doi": "10.48550/arXiv.2304.02643"}) == "2304.02643"
    # an ACM DOI holds a number shaped like an arXiv id: never taken for one
    assert bi.arxiv_id({"doi": "10.1145/3292500.3330701", "pages": "2304.02643"}) == ""
    assert bi.arxiv_id({"eprint": "hal-01234567", "archiveprefix": "HAL"}) == ""
    assert bi.doi({"doi": "https://doi.org/10.1109/CVPR.2016.90"}) == "10.1109/cvpr.2016.90"
    assert bi.doi({"url": "https://doi.org/10.1145/3292500.3330701"}) == "10.1145/3292500.3330701"
    assert bi.doi({"doi": "10.48550/arXiv.2304.02643"}) == ""
    assert bi.authors({"author": "Kirillov, Alexander and Eric Mintun and others"}) == ["Alexander Kirillov", "Eric Mintun"]


# ---------------- matching ----------------
SAM = {"type": "inproceedings", "title": "Segment Anything", "authors": ["Alexander Kirillov", "Eric Mintun"],
       "booktitle": "ICCV", "year": "2023", "pages": "3992--4003", "doi": "10.1109/ICCV51070.2023.00371",
       "dblp_key": "conf/iccv/KirillovMRMRGXW23"}
RESNET = {"type": "inproceedings", "title": "Deep Residual Learning for Image Recognition",
          "authors": ["Kaiming He", "Xiangyu Zhang"], "booktitle": "CVPR", "year": "2016", "pages": "770--778",
          "doi": "10.1109/CVPR.2016.90", "dblp_key": "conf/cvpr/HeZRS16"}


def library(tmp_path):
    L = Library(tmp_path)
    for rec, arx in ((SAM, "2304.02643"), (RESNET, "")):
        p = L.create_paper({"title": rec["title"], "arxiv_id": arx}, None)
        L.save_meta(bib_store.apply_resolved(L, CFG, p, Resolved(dict(rec), "dblp", "https://dblp.org/rec/" + rec["dblp_key"])))
    return L


def test_library_match_by_doi_arxiv_then_title(tmp_path):
    L = library(tmp_path)
    idx = bi.LibIndex.build(L.papers())
    sam = next(p for p in L.papers() if p["title"] == "Segment Anything")["id"]
    assert bi.library_match(idx, {"doi": "10.1109/iccv51070.2023.00371", "title": "x"})[:2] == (sam, "doi")
    assert bi.library_match(idx, {"eprint": "2304.02643v3", "title": "x"})[:2] == (sam, "arxiv")
    hit = bi.library_match(idx, {"title": "Segment {A}nything.", "author": "Kirillov, Alexander"})
    assert hit[:2] == (sam, "title") and hit[2] >= 0.93
    # the same title by other people is never a strong match
    assert bi.library_match(idx, {"title": "Segment Anything", "author": "Nobody, Some"})[2] < 0.93
    # a grey-zone title is reported with its score, for the user to decide
    grey = bi.library_match(idx, {"title": "Segment Anything Everywhere All at Once"})
    assert grey is None or grey[2] < 0.93
    assert bi.library_match(idx, {"title": "Attention Is All You Need"}) is None


# ---------------- preview and apply, against fake sources ----------------
DBLP_RECORDS = {
    "conf/nips/VaswaniSPUJGKP17": {"title": "Attention is All you Need", "type": "Inproceedings", "year": "2017",
                                    "venue": "NIPS", "authors": ["Ashish Vaswani", "Noam Shazeer"], "pages": "5998--6008",
                                    "procTitle": "Advances in Neural Information Processing Systems 30"},
}

USER_BIB = r"""
@inproceedings{kirillov2023segment,
  title = {Segment Anything}, author = {Kirillov, Alexander and Mintun, Eric},
  booktitle = {ICCV}, year = {2023}, doi = {10.1109/ICCV51070.2023.00371}}
@inproceedings{he2016resnet,
  title = {Deep Residual Learning for Image Recognition}, author = {He, Kaiming and Zhang, Xiangyu},
  booktitle = {CVPR}, year = {2016}}
@inproceedings{vaswani2017attention,
  title = {Attention Is All You Need}, author = {Vaswani, Ashish and Shazeer, Noam},
  booktitle = {NeurIPS}, year = {2017}, keywords = {transformers}}
@article{doe2020unknown,
  title = {An Unpublished Note on Nothing in Particular}, author = {Doe, Jane},
  journal = {Journal of Nothing}, year = {2020}}
"""


def sources(fake=None, log=None, crossref_down=False, crossref=None):
    fake = fake or FakeDblp(DBLP_RECORDS)

    def handler(req: httpx.Request):
        url = str(req.url)
        if log is not None:
            log.append(url)
        if url.startswith("https://sparql.dblp.org/"):
            return fake.response(req)
        if "api.crossref.org" in url:
            if crossref_down:
                return httpx.Response(503, text="busy")
            works = (crossref or {}).get("works", {})
            if req.url.path != "/works":
                doi = req.url.path.removeprefix("/works/").lower()
                if doi in works:
                    return httpx.Response(200, json={"status": "ok", "message": works[doi]})
                return httpx.Response(404, text="Resource not found.")
            return httpx.Response(200, json={"status": "ok", "message": {"items": (crossref or {}).get("items", [])}})
        if "arxiv.org/pdf/" in url:
            return httpx.Response(200, content=b"%PDF-1.4 fake")
        return httpx.Response(404, text="not found")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def preview(L, text, **kw):
    async def go():
        async with sources(**kw) as c:
            return await collect(service.preview_bib_import(L, CFG, text, "refs.bib", c))
    events = run(go())
    return events, events[-1]["result"]


def apply(L, plan, **kw):
    async def go():
        async with sources() as c:
            return await collect(service.apply_bib_import(L, CFG, plan["id"], client=c, **kw))
    return run(go())[-1]["result"]


def test_preview_says_what_each_entry_would_do(tmp_path):
    L = library(tmp_path)
    before = {p["id"]: p["bib"]["raw"] for p in L.papers()}
    events, plan = preview(L, USER_BIB)
    rows = {r["key"]: r for r in plan["rows"]}
    assert rows["kirillov2023segment"]["kind"] == "in_library" and rows["kirillov2023segment"]["key_state"] == "same"
    he = rows["he2016resnet"]
    assert he["kind"] == "in_library" and he["key_state"] == "other" and he["library"]["key"] == "he2016deep"
    assert "rename" in he["actions"] and he["action"] == "file"  # never renamed unless the user asks
    va = rows["vaswani2017attention"]
    assert va["kind"] == "new" and va["found"] == "resolved" and va["source"] == "dblp" and va["action"] == "add"
    assert va["rendered"].startswith("@inproceedings{vaswani2017attention,")  # the user's key, the house style
    doe = rows["doe2020unknown"]
    assert doe["found"] == "not_found" and doe["action"] == "paste" and doe["notes"] == []
    assert plan["summary"] | {} == {"total": 4, "resolved": 1, "unresolved": 1, "same_key": 1, "other_key": 1,
                                    "conflicts": 0, "unreadable": 0}
    # progress was streamed, one line per lookup; only entries not in the library were looked up
    looking = [e for e in events if e["t"] == "status" and e.get("n")]
    assert [e["n"] for e in looking] == [1, 2] and all(e["total"] == 2 for e in looking)
    assert {p["id"]: p["bib"]["raw"] for p in L.papers()} == before  # a preview writes nothing


def test_an_imported_paper_keeps_its_own_identifiers_and_title(tmp_path):
    # the paper's own identifiers and title are those in the user's entry; a found record's stay in bib.record
    rec = {**DBLP_RECORDS["conf/nips/VaswaniSPUJGKP17"], "doi": "10.5555/3295222.3295349"}
    L = Library(tmp_path)
    text = USER_BIB.split("@article{doe2020unknown")[0].replace("keywords = {transformers}", "eprint = {1706.03762}")
    async def go():
        async with sources(fake=FakeDblp({"conf/nips/VaswaniSPUJGKP17": rec})) as c:
            ev = await collect(service.preview_bib_import(L, CFG, text, "refs.bib", c))
            return await collect(service.apply_bib_import(L, CFG, ev[-1]["result"]["id"], client=c))
    run(go())
    va = next(p for p in L.papers() if p["bib"]["key"] == "vaswani2017attention")
    assert va["bib"]["record"]["doi"] == "10.5555/3295222.3295349"
    assert va["arxiv_id"] == "1706.03762" and not va.get("doi")
    assert va["id_from"] == {"arxiv_id": "import", "title": "import"}
    assert va["id_title"] == "Attention Is All You Need" and va["title"] == "Attention is All you Need"


def test_cant_keep_as_written_is_said_only_where_it_would_be_kept_as_written(tmp_path):
    # three @article entries without a journal: one already in the library, one found on dblp, one found nowhere
    L = library(tmp_path)
    text = r"""
@article{kirillov2023segment, title = {Segment Anything}, author = {Kirillov, Alexander and Mintun, Eric}, year = {2023},
  doi = {10.1109/ICCV51070.2023.00371}}
@article{vaswani2017attention, title = {Attention Is All You Need}, author = {Vaswani, Ashish and Shazeer, Noam}, year = {2017}}
@article{doe2020unknown, title = {An Unpublished Note on Nothing in Particular}, author = {Doe, Jane}, year = {2020}}
"""
    _, plan = preview(L, text)
    rows = {r["key"]: r for r in plan["rows"]}
    sam, va, doe = rows["kirillov2023segment"], rows["vaswani2017attention"], rows["doe2020unknown"]
    assert sam["kind"] == "in_library" and "invalid" not in sam["problems"]
    assert va["found"] == "resolved" and va["action"] == "add" and "invalid" not in va["problems"]
    assert "paste" not in va["actions"]  # still can't be kept as written, it just isn't what would happen
    assert doe["found"] == "not_found" and "invalid" in doe["problems"] and "journal" in doe["invalid"]
    assert doe["action"] == "skip" and "paste" not in doe["actions"]
    assert plan["summary"]["conflicts"] == 1


def test_apply_keeps_the_users_key_and_reports_other_keys(tmp_path):
    L = library(tmp_path)
    f = L.create_folder("Thesis")["id"]
    _, plan = preview(L, USER_BIB)
    out = apply(L, plan, folder=f)
    papers = {p["bib"]["key"]: p for p in L.papers()}
    va = papers["vaswani2017attention"]
    assert va["bib"]["status"] == "dblp" and va["bib"]["record"]["dblp_key"] == "conf/nips/VaswaniSPUJGKP17"
    assert va["bib"]["raw"].startswith("@inproceedings{vaswani2017attention,") and "keywords" not in va["bib"]["raw"]
    assert va["bib"]["history"][-1]["status"] == "imported" and "keywords = {transformers}" in va["bib"]["history"][-1]["raw"]
    assert f in va["folders"]
    doe = papers["doe2020unknown"]
    assert doe["bib"]["status"] == "manual" and doe["bib"]["raw"] == plan["rows"][3]["raw"].strip()
    assert doe["bib"]["imported"]["found"] == "not_found" and shown(doe["bib"]["lookup_error"])
    # already in the library: filed into the folder, keys unchanged, the other key reported
    assert "he2016deep" in papers and "he2016resnet" not in papers and f in papers["he2016deep"]["folders"]
    assert [(r["key"], r["library_key"]) for r in out["key_report"]] == [("he2016resnet", "he2016deep")]
    assert {x["key"] for x in out["added"]} == {"vaswani2017attention"} and len(out["pasted"]) == 1
    assert len(L.papers()) == 4


def test_rename_only_when_the_user_chooses_it(tmp_path):
    L = library(tmp_path)
    _, plan = preview(L, USER_BIB)
    out = apply(L, plan, choices={"1": {"action": "rename"}, "2": {"action": "skip"}, "3": {"action": "skip"}})
    keys = {p["bib"]["key"] for p in L.papers()}
    assert "he2016resnet" in keys and "he2016deep" not in keys and out["key_report"] == []
    he = next(p for p in L.papers() if p["bib"]["key"] == "he2016resnet")
    assert he["bib"]["key_history"][-1] | {"at": 0} == {"from": "he2016deep", "to": "he2016resnet", "at": 0}


def test_a_key_used_by_another_paper_is_a_conflict_never_a_silent_suffix(tmp_path):
    L = library(tmp_path)
    text = "@article{he2016deep, title = {An Unrelated Paper About Soil}, author = {Doe, Jane}, journal = {Soil}, year = {2016}}"
    _, plan = preview(L, text)
    row = plan["rows"][0]
    assert row["kind"] == "new" and "key_taken" in row["problems"] and row["action"] == "skip"
    assert row["key_owner"]["title"] == "Deep Residual Learning for Image Recognition"
    out = apply(L, plan, choices={"0": {"action": "paste"}})  # keeping the key: refused
    assert out["failed"] and len(L.papers()) == 2
    _, plan = preview(L, text)
    out = apply(L, plan, choices={"0": {"action": "paste", "keep_key": False}})  # a key from the pattern instead
    assert out["pasted"][0]["key"] == "doe2016unrelated"


def test_duplicates_inside_the_file(tmp_path):
    L = Library(tmp_path)
    text = USER_BIB.split("@article")[0].split("@inproceedings{vaswani")[0]  # sam + he, not in this library
    text += ("@misc{dup, title = {Attention Is All You Need}, author = {Vaswani, Ashish}, year = {2017}}\n"
             "@misc{dup2, title = {Attention is all you need}, author = {Vaswani, Ashish}, year = {2017}}\n"
             "@misc{dup, title = {Something Else Entirely Here}, year = {2017}}\n")
    _, plan = preview(L, text)
    rows = plan["rows"]
    assert "dup_in_file" in rows[3]["problems"] and rows[3]["dup_of"] == 2 and rows[3]["action"] == "skip"
    assert "dup_key" in rows[4]["problems"] and rows[4]["dup_of"] == 2 and rows[4]["action"] == "skip"


def test_couldnt_ask_is_not_not_found(tmp_path):
    L = Library(tmp_path)
    text = "@article{doe2020x, title = {An Unpublished Note on Nothing in Particular}, author = {Doe, Jane}, journal = {J}, year = {2020}}"
    _, plan = preview(L, text, fake=FakeDblp(down=True), crossref_down=True)
    row = plan["rows"][0]
    assert row["found"] == "failed" and row["action"] == "paste" and row["notes"]
    assert any("dblp" in n.lower() for n in row["notes"]) and any("Crossref" in n for n in row["notes"])
    apply(L, plan)
    p = L.papers()[0]
    assert p["bib"]["status"] == "manual" and p["bib"]["imported"]["found"] == "failed"
    err = shown(p["bib"]["lookup_error"])
    assert "Crossref" in err and err != shown({"k": "bib.notFound", "v": {}})


GIZMO = {"type": "journal-article", "title": ["Widgets and Gizmos in Practice"], "DOI": "10.5555/gizmo",
         "author": [{"given": "Ann", "family": "Smith"}], "issued": {"date-parts": [[2019]]},
         "container-title": ["Journal of Gizmos"]}


def test_a_record_that_disagrees_is_left_for_review(tmp_path):
    L = Library(tmp_path)
    # Crossref has this title by another first author: found by title alone, rejected with the reason
    text = "@article{mine, title = {Widgets and Gizmos in Practice}, author = {Jones, Bob}, journal = {J}, year = {2019}}"
    cr = {"items": [{"title": ["Widgets and Gizmos in Practice"], "DOI": "10.5555/gizmo"}], "works": {"10.5555/gizmo": GIZMO}}
    _, plan = preview(L, text, crossref=cr)
    row = plan["rows"][0]
    assert row["found"] == "rejected" and row["conflict"] == "authors" and row["action"] == "paste"
    assert "add" not in row["actions"] and row["notes"]
    # the same authors ten years apart: not contradicted, but not clearly this entry either: the user decides
    text2 = text.replace("Jones, Bob", "Smith, Ann").replace("2019", "2009")
    _, plan2 = preview(L, text2, crossref=cr)
    assert plan2["rows"][0]["found"] == "review" and "add" in plan2["rows"][0]["actions"]
    async def go():
        async with sources(crossref=cr) as c:
            return await collect(service.apply_bib_import(L, CFG, plan["id"], client=c))
    run(go())
    p = L.papers()[0]
    assert p["bib"]["status"] == "manual" and p["bib"]["imported"]["found"] == "rejected" and p["bib"]["key"] == "mine"
    assert shown(p["bib"]["lookup_error"]) and p["bib"]["record"] is None


def test_an_identifier_does_not_vouch_for_another_title(tmp_path):
    L = Library(tmp_path)
    # the entry's DOI belongs to another paper (a typo): the record it leads to is not taken silently
    text = "@article{mine, title = {Something Entirely Different}, author = {Smith, Ann}, journal = {J}, year = {2019}, doi = {10.5555/gizmo}}"
    _, plan = preview(L, text, crossref={"works": {"10.5555/gizmo": GIZMO}})
    assert plan["rows"][0]["found"] == "review" and plan["rows"][0]["action"] == "paste"
    # the same DOI with its own title is found
    text = text.replace("Something Entirely Different", "Widgets and Gizmos in Practice")
    _, plan = preview(L, text, crossref={"works": {"10.5555/gizmo": GIZMO}})
    assert plan["rows"][0]["found"] == "resolved" and plan["rows"][0]["source"] == "doi"


def test_bad_keys_and_missing_crossref_parents_are_said(tmp_path):
    L = Library(tmp_path)
    text = ("@misc{m\u00fcller2020, title = {An Unknown Note About Rocks}, year = {2020}}\n"
            "@inproceedings{orphan, title = {An Orphan Paper on Stones}, author = {Doe, Jane}, booktitle = {B}, year = {2020}, crossref = {gone}}\n")
    _, plan = preview(L, text)
    bad, orphan = plan["rows"]
    assert "bad_key" in bad["problems"] and bad["action"] == "skip"
    assert "crossref_missing" in orphan["problems"] and orphan["action"] == "paste"
    out = apply(L, plan, choices={"0": {"action": "paste", "keep_key": False}})
    assert out["pasted"][0]["key"] == "anon2020unknown" and "crossref" not in L.get(out["pasted"][1]["id"])["bib"]["raw"]


def test_a_percent_inside_an_entry_does_not_hide_the_next_one():
    f = bi.parse_file("@misc{a, title = {100% sure}} @misc{b, title = {B}}\n  % @misc{c, title={C}}")
    assert [b.key for b in f.entries] == ["a", "b"]


def test_lookups_are_paced_one_entry_at_a_time(tmp_path, _paced_without_waiting):
    L = Library(tmp_path)
    log = []
    text = "".join(f"@misc{{k{i}, title = {{Unknown Paper Number {i} About Things}}, year = {{2020}}}}\n" for i in range(4))
    starts = []
    wait = pacing.BIB_IMPORT.wait

    async def timed():
        await wait()
        starts.append(_paced_without_waiting["t"])
    pacing.BIB_IMPORT.wait = timed
    try:
        preview(L, text, log=log)
    finally:
        pacing.BIB_IMPORT.wait = wait
    # one entry after another, at least a second apart (the dblp pacer may already have taken that second)
    assert len(starts) == 4 and all(b - a >= 1.0 - 1e-6 for a, b in zip(starts, starts[1:]))
    assert len([u for u in log if "api.crossref.org" in u]) == 4  # Crossref asked once per entry, in turn


def test_arxiv_pdfs_only_when_asked_and_paced(tmp_path, _paced_without_waiting):
    L = Library(tmp_path)
    text = "@misc{sam, title = {Some Preprint Title Nobody Has}, author = {Doe, Jane}, year = {2023}, eprint = {2304.02643}, archivePrefix = {arXiv}}"
    _, plan = preview(L, text)
    out = apply(L, plan)
    assert not L.papers()[0]["has_pdf"] and out["pdfs"]["fetched"] == 0
    L2 = Library(tmp_path / "two")
    _, plan = preview(L2, text)
    before = len([n for n, _ in _paced_without_waiting["waits"] if n == "arxiv"])
    out = apply(L2, plan, fetch_pdfs=True)
    assert out["pdfs"]["fetched"] == 1 and L2.papers()[0]["has_pdf"] and L2.papers()[0]["arxiv_id"] == "2304.02643"
    assert len([n for n, _ in _paced_without_waiting["waits"] if n == "arxiv"]) == before + 1  # the PDF waited its turn


def test_unreadable_blocks_and_crossref_parents_are_rows(tmp_path):
    L = Library(tmp_path)
    _, plan = preview(L, TRICKY)
    kinds = [r["kind"] for r in plan["rows"]]
    assert kinds[3:] == ["parent", "unreadable", "unreadable"] and plan["summary"]["unreadable"] == 2
    assert plan["rows"][3]["action"] == "skip" and plan["preambles"] == 1
    out = apply(L, plan)
    child = next(p for p in L.papers() if p["bib"]["key"] == "child")
    assert child["bib"]["status"] == "manual" and "crossref" not in child["bib"]["raw"]
    assert len(out["skipped"]) == 3


def test_apply_takes_no_records_from_the_client_and_expires(tmp_path):
    L = Library(tmp_path)
    with pytest.raises(ValueError):
        run(collect(service.apply_bib_import(L, CFG, "nope")))
    _, plan = preview(L, USER_BIB)
    out = apply(L, plan, choices={"3": {"action": "add"}})  # no record was found for it: "add" is not offered
    assert out["failed"][0]["key"] == "doe2020unknown"


def test_apply_import_is_a_typed_input(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    with pytest.raises(TypeError):
        bib_store.apply_import(L, CFG, p, "@misc{x, title={y}}", None)
    with pytest.raises(TypeError):
        bib_store.apply_import(L, CFG, p, bib_store.ImportedEntry("r", "s", "k"), {"record": SAM})


def test_endpoints_stream_the_preview_then_apply(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    real = service._client
    monkeypatch.setattr(service, "_client", lambda: sources())
    try:
        tc = TestClient(server.app, base_url="http://localhost")
        r = tc.post("/api/bib/import/preview", json={"text": USER_BIB, "name": "refs.bib"})
        lines = [json.loads(x) for x in r.text.splitlines() if x.strip()]
        assert lines[-1]["t"] == "done", lines[-1]
        plan = lines[-1]["result"]
        r = tc.post("/api/bib/import/apply", json={"id": plan["id"]})
        done = json.loads(r.text.splitlines()[-1])
        assert done["t"] == "done" and len(done["result"]["added"]) + len(done["result"]["pasted"]) == 4
        listed = {p["bib_key"]: p for p in tc.get("/api/papers").json()}
        assert listed["doe2020unknown"]["imported"] and listed["doe2020unknown"]["bib_status"] == "manual"
    finally:
        monkeypatch.setattr(service, "_client", real)
        server._state.clear()


# ---------------- .tex citations ----------------
TEX = r"""
\documentclass{article}
% \cite{commented}
Segment anything \cite{kirillov2023segment} and ResNet~\citep[p.~3]{he2016resnet, vaswani2017attention}.
\citet*{missing2024}, \parencite[see][12]{kirillov2023segment}, \textcite{he2016deep} 100\% sure.
\autocite{a1} \footcite{a2} \nocite{*} \Citeauthor{a3} \citeyear{a4}
"""


def test_cited_keys_from_every_common_cite_command():
    assert bi.cited_keys(TEX) == ["kirillov2023segment", "he2016resnet", "vaswani2017attention", "missing2024",
                                  "he2016deep", "a1", "a2", "a3", "a4"]


def test_cited_keys_against_the_library(tmp_path):
    L = library(tmp_path)
    he = next(p for p in L.papers() if p["bib"]["key"] == "he2016deep")
    bib_store.rename_key(L, he["id"], "he2016resnet")
    out = service.cited_keys_report(L, TEX)
    state = {r["key"]: r["state"] for r in out["keys"]}
    assert state["kirillov2023segment"] == "ok" and state["he2016resnet"] == "ok"
    assert state["he2016deep"] == "other_key"  # cited under the key the paper had before a rename
    assert state["missing2024"] == "missing" and out["missing"] == 6 and out["other_key"] == 1


# ---------------- review fixes ----------------
CROSSREF_DOI = r"""
@inproceedings{child, title = {A Child Paper}, author = {Doe, Jane}, crossref = {procs}, pages = {1--2}}
@proceedings{procs, title = {The Proceedings}, editor = {Roe, Rick}, year = {2020}, publisher = {ACM},
  doi = {10.1234/procs}, url = {https://example.org/procs}, isbn = {978-0-00-000000-0}, pages = {1--200},
  eprint = {2001.00001}, archiveprefix = {arXiv}, author = {Roe, Rick}, note = {The volume}}
"""


def test_a_crossref_child_inherits_the_container_never_its_identifiers(tmp_path):
    child, _ = bi.parse_file(CROSSREF_DOI).entries
    f = child.fields
    assert f["booktitle"] == "The Proceedings" and f["editor"] == "Roe, Rick" and f["publisher"] == "ACM"
    assert f["year"] == "2020" and f["pages"] == "1--2" and f["author"] == "Doe, Jane"
    for k in ("doi", "url", "isbn", "eprint", "archiveprefix", "note"):
        assert k not in f, k
    assert bi.doi(f) == "" and bi.arxiv_id(f) == ""
    # a parent that is itself an arXiv listing (dblp's CoRR form) gives its venue, not its arXiv id
    corr = bi.parse_file("@inproceedings{c, title = {C}, crossref = {p}}\n"
                         "@proceedings{p, title = {P}, journal = {CoRR}, volume = {abs/2001.00001}}").entries[0]
    assert corr.fields["journal"] == "CoRR" and bi.arxiv_id(corr.ident) == ""
    s = parse_entry(child.standalone).fields
    assert "doi" not in s and "url" not in s and s["booktitle"] == "The Proceedings"
    # the volume is in the library: the child is not taken for it
    L = Library(tmp_path)
    p = L.create_paper({"title": "The Proceedings"}, None)
    L.save_meta(bib_store.apply_resolved(L, CFG, p, Resolved(
        {"type": "proceedings", "title": "The Proceedings", "authors": ["Rick Roe"], "year": "2020",
         "doi": "10.1234/procs"}, "crossref", "https://doi.org/10.1234/procs")))
    _, plan = preview(L, CROSSREF_DOI)
    row = plan["rows"][0]
    assert row["key"] == "child" and row["kind"] == "new" and row["doi"] == ""


def test_a_preview_applies_only_to_the_library_it_was_made_for(tmp_path):
    A, B = Library(tmp_path / "a"), Library(tmp_path / "b")
    _, plan = preview(A, "@misc{draft2026private, title = {Private Working Draft}, author = {Doe, Jane}, year = {2026}}")
    with pytest.raises(ValueError, match=tr("bibImport.otherLibrary")[:6]):
        apply(B, plan)
    assert B.papers() == []
    out = apply(A, plan)  # the plan is kept for the library it belongs to
    assert len(out["pasted"]) == 1 and [p["bib"]["key"] for p in A.papers()] == ["draft2026private"]


def test_string_expansion_is_bounded():
    # each definition doubles the last: 10 * 2**24 characters if expanded in full
    doubling = '@string{a = "0123456789"}\n' + "@string{a = a # a}\n" * 24
    f = bi.parse_file(doubling + "@misc{big, title = a, year = 2020}\n@misc{fine, title = {Fine}, year = 2020}")
    big, fine = f.blocks
    assert big.type == "" and big.error == "too_long" and big.key == "big" and "title = a" in big.raw
    assert fine.type == "misc" and fine.fields["title"] == "Fine"
    assert all(len(v) <= bi.MAX_VALUE for v in f.strings.values())
    # self and mutual references end (expansion is eager): the names are undefined, said as such
    loop = bi.parse_file("@string{a = b}\n@string{b = a # a}\n@string{c = c}\n@misc{x, title = a # c, year = 2020}")
    assert loop.entries[0].undefined == ["b", "c"]
    # many references to one long macro: the file's budget runs out, the rest are unreadable, nothing hangs
    long = "@string{t = {" + "x" * (bi.MAX_VALUE - 10) + "}}\n"
    many = long + "".join(f"@misc{{e{i}, title = t}}\n" for i in range(bi.EXPAND_BUDGET // bi.MAX_VALUE + 5))
    blocks = bi.parse_file(many).blocks
    assert blocks[0].type == "misc" and blocks[-1].error == "too_long"
    assert sum(len(b.fields.get("title", "")) for b in blocks) <= bi.EXPAND_BUDGET + bi.MAX_VALUE
    # and the same through crossref: a long parent copied into many children
    parent = "@proceedings{p, title = {" + "y" * (bi.MAX_VALUE - 10) + "}}\n"
    kids = "".join(f"@inproceedings{{k{i}, title = {{K}}, crossref = {{p}}}}\n" for i in range(bi.EXPAND_BUDGET // bi.MAX_VALUE + 5))
    blocks = bi.parse_file(kids + parent).blocks
    assert blocks[0].type == "inproceedings" and blocks[-2].error == "too_long"


def test_a_large_ordinary_file_is_read_in_full():
    # 6,000 short crossref children of a few parents, every one using journal-length macros: nothing is too long
    # a real proceedings names a dozen editors: each child inherits about 450 characters, 2.7M in all
    eds = " and ".join(f"Editorname{n}, Firstname" for n in range(12))
    org = "Association for Something Rather Long and Its Special Interest Group on Things"
    head = "".join(f'@string{{v{j} = "Proceedings of the {j}th International Conference on Something Long"}}\n'
                   for j in range(20))
    parents = "".join(f"@proceedings{{p{j}, title = v{j} # \" (Conf{j})\", publisher = {{Some Publisher}}, "
                      f"address = {{Some City}}, year = {{2020}}, editor = {{{eds}}}, organization = {{{org}}}}}\n"
                      for j in range(20))
    kids = "".join(f"@inproceedings{{k{i}, title = {{Paper {i}}}, author = {{Doe, Jane}}, booktitle = v{i % 20}, "
                   f"crossref = {{p{i % 20}}}}}\n" for i in range(6000))
    f = bi.parse_file(head + parents + kids)
    assert len(f.entries) == 6020 and not [b for b in f.blocks if b.error]


OTHER = {"type": "journal-article", "title": ["Gadgets and Gizmos Revisited"], "DOI": "10.1234/other",
         "author": [{"given": "Ann", "family": "Smith"}], "issued": {"date-parts": [[2019]]},
         "container-title": ["Journal of Gizmos"]}


def test_a_title_match_with_another_doi_is_never_written(tmp_path):
    # the entry's DOI is unknown to dblp and Crossref (404); a Crossref title search finds the same title, author
    # and year under another DOI: the shared rule (resolver.title_match_conflict) rejects it, with the reason
    L = Library(tmp_path)
    text = ("@article{own2019gadgets, title = {Gadgets and Gizmos Revisited}, author = {Smith, Ann}, "
            "journal = {Journal of Gizmos}, year = {2019}, doi = {10.1234/own}}")
    cr = {"items": [{"title": ["Gadgets and Gizmos Revisited"], "DOI": "10.1234/other"}],
          "works": {"10.1234/other": OTHER}}
    _, plan = preview(L, text, crossref=cr)
    row = plan["rows"][0]
    assert row["found"] == "rejected" and row["conflict"] == "doi"
    assert "add" not in row["actions"] and row["action"] == "paste"
    async def go():
        async with sources(crossref=cr) as c:
            return await collect(service.apply_bib_import(L, CFG, plan["id"], client=c))
    run(go())
    p = L.papers()[0]
    assert p["bib"]["status"] == "manual" and "10.1234/own" in p["bib"]["raw"]
    assert p["bib"]["record"] is None and p.get("doi") == "10.1234/own" and p["bib"]["imported"]["found"] == "rejected"
    assert "10.1234/other" not in p["bib"]["raw"] + json.dumps(p["bib"]["history"])
    assert "10.1234/other" in shown(p["bib"]["lookup_error"])  # the reason, said


# ---------------- library safety (per-paper locks, trash, read-only) ----------------
def test_a_found_entry_keeps_the_users_key(tmp_path):
    # the key is pinned under the same locks that check it (apply_resolved re-reads the paper under its lock)
    L = library(tmp_path)
    _, plan = preview(L, USER_BIB.replace("vaswani2017attention", "myAttentionKey"))
    out = apply(L, plan)
    assert [x["key"] for x in out["added"]] == ["myAttentionKey"]
    assert any(p["bib"]["key"] == "myAttentionKey" and p["bib"]["status"] == "dblp" for p in L.papers())


def test_a_key_held_by_a_trashed_paper_is_taken(tmp_path):
    L = Library(tmp_path)
    _, plan = preview(L, "@misc{held2020, title = {A Paper Now in the Trash}, year = {2020}}")
    apply(L, plan)
    L.delete_paper(L.papers()[0]["id"])  # to the trash: restorable, so its key stays reserved
    _, plan = preview(L, "@misc{held2020, title = {Quite Another Note}, year = {2021}}")
    row = plan["rows"][0]
    assert "key_trashed" in row["problems"] and row["action"] == "skip" and row["key_owner"]["trashed"]
    out = apply(L, plan, choices={"0": {"action": "paste"}})
    assert out["failed"] and L.papers() == []


def test_a_key_taken_while_the_paper_is_made_is_refused(tmp_path, monkeypatch):
    # another writer takes the key between the check and the write: the check under the lock refuses it
    L = Library(tmp_path)
    _, plan = preview(L, "@misc{race2020, title = {A Race for One Key}, year = {2020}}")
    create = L.create_paper

    def racing(meta, pdf):
        other = create({"title": "Someone Else"}, None)
        bib_store.apply_import(L, CFG, other, bib_store.ImportedEntry("@misc{race2020, title={S}}", "@misc{race2020, title={S}}", "race2020"), None)
        monkeypatch.setattr(L, "create_paper", create)
        return create(meta, pdf)
    monkeypatch.setattr(L, "create_paper", racing)
    out = apply(L, plan)
    assert out["failed"] and [p["bib"]["key"] for p in L.papers()] == ["race2020"]


def test_a_paper_trashed_meanwhile_is_skipped_and_said(tmp_path, monkeypatch):
    L = library(tmp_path)
    f = L.create_folder("Thesis")["id"]
    _, plan = preview(L, USER_BIB)
    sam = next(p["id"] for p in L.papers() if p["bib"]["key"] == "kirillov2023segment")
    he = next(p["id"] for p in L.papers() if p["bib"]["key"] == "he2016deep")
    L.delete_paper(sam)  # before the apply
    real = service._file_into

    def trash_first(lib, meta, folder):  # while the apply runs
        if meta["id"] == he:
            lib.delete_paper(he)
        return real(lib, meta, folder)
    monkeypatch.setattr(service, "_file_into", trash_first)
    out = apply(L, plan, folder=f, choices={"2": {"action": "skip"}, "3": {"action": "skip"}})
    gone = {x["key"]: x["message"] for x in out["failed"]}
    assert gone == {"kirillov2023segment": tr("bibImport.gone"), "he2016resnet": tr("bibImport.gone")}
    assert out["filed"] == [] and {t["id"] for t in L.trashed()} == {sam, he}
    assert all(f not in t.get("folders", []) for t in L.trashed())


def test_nothing_is_written_when_a_paper_the_plan_touches_is_read_only(tmp_path):
    import os
    L = library(tmp_path)
    f = L.create_folder("Thesis")["id"]
    _, plan = preview(L, USER_BIB)
    he = next(p["id"] for p in L.papers() if p["bib"]["key"] == "he2016deep")
    bib = L.pdir(he) / "bib.json"  # written by a newer Snowlit (sync delivered it after the preview)
    os.chmod(bib, 0o644)
    bib.write_text(json.dumps(json.loads(bib.read_text(encoding="utf-8")) | {"version": 99}), encoding="utf-8")
    before = sorted(p["id"] for p in L.papers())
    with pytest.raises(Exception):
        apply(L, plan, folder=f)
    assert L.read_only and sorted(p["id"] for p in L.papers()) == before
    assert all(f not in p.get("folders", []) for p in L.papers())


def test_import_calls_are_json_only(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    try:
        tc = TestClient(server.app, base_url="http://localhost")
        for path in ("/api/bib/import/preview", "/api/bib/import/apply", "/api/bib/cited-keys"):
            assert tc.post(path, content=b"text=x", headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 415
            assert tc.post(path, files={"file": ("refs.bib", b"@misc{a, title={A}}")}).status_code == 415
            assert tc.post(path, json={"text": "", "id": "x"}, headers={"origin": "https://example.org"}).status_code == 403
        assert tc.post("/api/bib/cited-keys", json={"text": "\\cite{a}"}).status_code == 200
    finally:
        server._state.clear()


def test_the_summary_counts_only_entries_that_can_be_kept_as_written(tmp_path):
    # an entry no source has and BibTeX would reject (an @article without its journal) is skipped by default:
    # it is a conflict to look at, never counted among the entries kept as written
    L = Library(tmp_path)
    text = ("@article{madeup2025, title = {A Made Up Paper Nobody Wrote}, author = {Doe, Jane}, year = {2025}}\n"
            "@misc{note2020, title = {An Unpublished Note on Nothing}, author = {Doe, Jane}, year = {2020}}\n")
    _, plan = preview(L, text)
    bad, ok = plan["rows"]
    assert "invalid" in bad["problems"] and bad["action"] == "skip" and "paste" not in bad["actions"]
    assert ok["action"] == "paste"
    assert plan["summary"]["unresolved"] == 1 and plan["summary"]["conflicts"] == 1


def test_a_pdf_attached_during_the_download_is_kept(tmp_path, _paced_without_waiting):
    # the import decided "no PDF yet", then the user attached one while arXiv was answering: theirs stays
    L = Library(tmp_path)
    text = "@misc{sam, title = {Some Preprint Title Nobody Has}, author = {Doe, Jane}, year = {2023}, eprint = {2304.02643}, archivePrefix = {arXiv}}"
    _, plan = preview(L, text)
    mine = b"%PDF-1.4 the user's own copy"
    wait = pacing.ARXIV.wait

    async def attach_meanwhile():
        await wait()
        L.attach_pdf(L.papers()[0]["id"], mine)
    pacing.ARXIV.wait = attach_meanwhile
    try:
        out = apply(L, plan, fetch_pdfs=True)
    finally:
        pacing.ARXIV.wait = wait
    p = L.papers()[0]
    assert L.pdf_path(p["id"]).read_bytes() == mine
    assert out["pdfs"]["fetched"] == 0 and [s["arxiv_id"] for s in out["pdfs"]["skipped"]] == ["2304.02643"]


def test_an_old_preview_does_not_undo_a_later_rename(tmp_path):
    # the paper's key changed after the preview: the old plan's rename is refused, the result names the current key
    L = library(tmp_path)
    _, plan = preview(L, USER_BIB)
    he = next(p["id"] for p in L.papers() if p["bib"]["key"] == "he2016deep")
    bib_store.rename_key(L, he, "newerChoice")
    out = apply(L, plan, choices={"1": {"action": "rename"}, "2": {"action": "skip"}, "3": {"action": "skip"}})
    assert L.get(he)["bib"]["key"] == "newerChoice" and out["renamed"] == []
    assert out["failed"][0]["key"] == "he2016resnet" and "newerChoice" in out["failed"][0]["message"]


def test_an_old_preview_does_not_file_a_paper_whose_identity_changed(tmp_path):
    L = library(tmp_path)
    f = L.create_folder("Thesis")["id"]
    _, plan = preview(L, USER_BIB)
    he = next(p["id"] for p in L.papers() if p["bib"]["key"] == "he2016deep")
    bib_store.set_identifiers(L, L.get(he), source="user", doi="10.1234/another.paper")
    out = apply(L, plan, folder=f, choices={"2": {"action": "skip"}, "3": {"action": "skip"}})
    assert f not in L.get(he).get("folders", []) and [x["key"] for x in out["failed"]] == ["he2016resnet"]
    assert [x["key"] for x in out["key_report"]] == []  # a key report for a paper the plan no longer describes

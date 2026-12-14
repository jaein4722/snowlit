"""Roadmap 5: is there a published version of this preprint? dblp, arXiv (author-supplied DOI, journal_ref,
comment) and Crossref relations, with recorded live responses (fixtures/published_live.json)."""
import asyncio
import json
from pathlib import Path

import httpx
import pytest

from snowlit import service
from snowlit.bib import bib_store
from snowlit.bib.resolver import Resolver
from snowlit.i18n import shown
from snowlit.storage import Library
from tests.dblp_fake import FakeDblp

LIVE = json.loads((Path(__file__).parent / "fixtures" / "published_live.json").read_text(encoding="utf-8"))
CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True, "jev": {"enabled": False}}
HIGGS = "Observation of a new particle in the search for the Standard Model Higgs boson with the ATLAS detector at the LHC"
NNMPO = "Neural network matrix product operator: A multi-dimensionally integrable machine learning potential"


def run(coro):
    return asyncio.run(coro)


def live_client(fake: FakeDblp | None = None, down: set = frozenset(), log: list | None = None):
    """arXiv and Crossref answer from the recordings; a source in `down` answers 503; dblp goes to `fake`."""
    fake = fake or FakeDblp()

    def handler(req: httpx.Request):
        url = str(req.url)
        if log is not None:
            log.append(url)
        if url.startswith("https://sparql.dblp.org/"):
            return fake.response(req)
        if "export.arxiv.org" in url:
            if "arxiv" in down:
                return httpx.Response(503, text="busy")
            body = LIVE["arxiv"].get(req.url.params.get("id_list", ""))
            return httpx.Response(200, text=body or "<feed xmlns='http://www.w3.org/2005/Atom'></feed>")
        if "api.crossref.org" in url:
            if "crossref" in down:
                return httpx.Response(503, text="busy")
            if req.url.path == "/works":
                f = req.url.params.get("filter", "")
                arx = f.split("arXiv.")[1].split(",")[0] if "arXiv." in f else ""
                return httpx.Response(200, json=LIVE["crossref_relation"].get(arx) or
                                      {"status": "ok", "message": {"items": [], "total-results": 0}})
            doi = req.url.path.removeprefix("/works/")
            if doi in LIVE["crossref"]:
                return httpx.Response(200, json=LIVE["crossref"][doi])
            return httpx.Response(404, text="Resource not found.")
        return httpx.Response(404, text="not found")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def preprint(L, title, arxiv_id, authors):
    p = L.create_paper({"title": title, "arxiv_id": arxiv_id, "authors": authors}, None)
    bib_store._apply(L, CFG, p, f"@misc{{x, title={{{title}}}, author={{{' and '.join(authors)}}}, year={{2024}}}}",
                     "arxiv", is_preprint=True, source_url=f"https://arxiv.org/abs/{arxiv_id}")
    return L.save_meta(p)


def check(L, p, **kw):
    return run(service.check_upgrade(L, CFG, p["id"], client=live_client(**kw)))


def sources(pub):
    return [(s["source"], s["answer"], s.get("kind", "")) for s in pub["sources"]]


def test_arxiv_doi_whose_record_agrees_confirms(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, HIGGS, "1207.7214", ["G. Aad", "T. Abajyan"])
    pub = check(L, p)["bib"]["published"]
    assert pub["status"] == "confirmed" and pub["stage"] == "vor"
    assert pub["target"]["doi"] == "10.1016/j.physletb.2012.08.020" and pub["target"]["venue"] == "Physics Letters B"
    assert ("arxiv", "found", "doi") in sources(pub) and ("arxiv", "found", "journal_ref") in sources(pub)
    jr = next(s for s in pub["sources"] if s.get("kind") == "journal_ref")
    assert jr["text"] == "Phys.Lett. B716 (2012) 1-29" and jr["at"] > 0
    assert next(s for s in pub["sources"] if s.get("kind") == "doi")["checked"] == "agrees"
    assert ("dblp", "none", "") in sources(pub) and ("crossref", "none", "") in sources(pub)


def test_arxiv_doi_whose_record_disagrees_is_only_a_candidate(tmp_path):
    L = Library(tmp_path)  # arXiv names "The ATLAS Collaboration", Crossref lists Aad first: the code can't tell
    p = preprint(L, HIGGS, "1207.7214", ["The ATLAS Collaboration"])
    pub = check(L, p)["bib"]["published"]
    assert pub["status"] == "candidate"
    assert next(s for s in pub["sources"] if s.get("kind") == "doi")["checked"] == "disagrees"


def test_crossref_relation_alone_is_supporting_evidence(tmp_path):
    L = Library(tmp_path)  # arXiv says nothing about it; the publisher registered has-preprint
    p = preprint(L, NNMPO, "2410.23858", ["Kentaro Hino", "Yuki Kurashige"])
    pub = check(L, p)["bib"]["published"]
    assert pub["status"] == "candidate" and pub["stage"] == "vor"
    assert ("crossref", "found", "has-preprint") in sources(pub) and ("arxiv", "none", "") in sources(pub)
    assert pub["target"]["doi"] == "10.1103/physrevresearch.7.023217" and pub["target"]["checked"] == "agrees"
    assert L.get(p["id"])["bib"]["status"] == "arxiv"  # nothing switched by itself


def test_accepted_without_a_published_record_is_an_accepted_manuscript(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, "DeepLab: Semantic Image Segmentation with Deep Convolutional Nets, Atrous Convolution, and "
                    "Fully Connected CRFs", "1606.00915", ["Liang-Chieh Chen", "George Papandreou"])
    pub = check(L, p)["bib"]["published"]
    assert pub["status"] == "candidate" and pub["stage"] == "accepted" and pub["target"] is None
    assert next(s for s in pub["sources"] if s.get("kind") == "comment")["text"] == "Accepted by TPAMI"


def test_every_source_answered_none_is_not_found(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, "Segment Anything", "2304.02643", ["Alexander Kirillov", "Eric Mintun"])
    log = []
    pub = check(L, p, log=log)["bib"]["published"]
    assert pub["status"] == "not_found" and pub["target"] is None
    assert {s for s, a, _ in sources(pub)} == {"dblp", "arxiv", "crossref"}
    assert any("relation.object" in u for u in log)


def test_a_source_that_could_not_be_asked_is_never_not_found(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, "Segment Anything", "2304.02643", ["Alexander Kirillov"])
    pub = check(L, p, down={"arxiv"})["bib"]["published"]
    assert pub["status"] == "failed"
    failed = next(s for s in pub["sources"] if s["source"] == "arxiv")
    assert failed["answer"] == "failed" and "503" in shown(failed["lookup_error"])
    pub = check(L, p, fake=FakeDblp(down=True), down={"arxiv", "crossref"})["bib"]["published"]
    assert pub["status"] == "failed" and {a for _, a, _ in sources(pub)} == {"failed"}


def test_one_source_down_does_not_hide_what_another_found(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, HIGGS, "1207.7214", ["G. Aad"])
    pub = check(L, p, fake=FakeDblp(down=True))["bib"]["published"]
    assert pub["status"] == "confirmed" and ("dblp", "failed", "") in sources(pub)
    q = preprint(Library(tmp_path / "b"), HIGGS, "1207.7214", ["G. Aad"])
    pub = check(Library(tmp_path / "b"), q, down={"crossref"})["bib"]["published"]  # the DOI's record couldn't be fetched
    assert pub["status"] == "candidate" and pub["target"]["checked"] == "unchecked"


def test_dblp_match_confirms_and_keeps_the_dblp_target(tmp_path):
    from tests.test_core import SAM_ICCV
    L = Library(tmp_path)
    p = preprint(L, "Segment Anything", "2304.02643", ["Alexander Kirillov", "Eric Mintun"])
    pub = check(L, p, fake=FakeDblp({"conf/iccv/KirillovMRMRGXW23": SAM_ICCV}))["bib"]["published"]
    assert pub["status"] == "confirmed" and pub["target"]["dblp_key"] == "conf/iccv/KirillovMRMRGXW23"


def test_published_check_is_kept_in_bib_json_and_only_from_a_typed_input(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, NNMPO, "2410.23858", ["Kentaro Hino"])
    check(L, p)
    on_disk = json.loads((L.pdir(p["id"]) / "bib.json").read_text(encoding="utf-8"))
    assert on_disk["version"] == 3 and on_disk["published"]["status"] == "candidate"
    assert "published" not in json.loads((L.pdir(p["id"]) / "meta.json").read_text(encoding="utf-8"))["bib"]
    with pytest.raises(TypeError):
        bib_store.record_published(L, L.get(p["id"]), {"status": "confirmed", "target": {"doi": "10.1/evil"}})


def test_switching_to_a_doi_found_version_keeps_the_key_and_the_preprint(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, NNMPO, "2410.23858", ["Kentaro Hino", "Yuki Kurashige"])
    key = L.get(p["id"])["bib"]["key"]
    check(L, p)
    m = run(service.apply_published(L, CFG, p["id"], client=live_client()))
    b = m["bib"]
    assert b["status"] == "doi" and not b["is_preprint"] and b["key"] == key
    assert b["record"]["doi"] == "10.1103/PhysRevResearch.7.023217" or b["record"]["doi"].lower() == \
        "10.1103/physrevresearch.7.023217"
    assert b["history"][-1]["status"] == "arxiv"  # the replaced record is kept
    assert b["published"]["status"] == "confirmed" and b["published"]["sources"][0]["kind"] == "record"
    assert ("crossref", "found", "has-preprint") in sources(b["published"])  # the earlier evidence stays


def test_switching_needs_a_found_target(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, "Segment Anything", "2304.02643", ["Alexander Kirillov"])
    check(L, p)
    with pytest.raises(ValueError):
        run(service.apply_published(L, CFG, p["id"], client=live_client()))


def test_verify_hook_still_works_for_the_dblp_part(tmp_path):
    from tests.test_core import SAM_ICCV
    hit = dict(SAM_ICCV, title="Segment Anything Model")  # grey zone title
    asked = []

    async def verify(ours, h):
        asked.append(h["key"])
        return 0.99

    async def go():
        async with live_client(fake=FakeDblp({"conf/iccv/KirillovMRMRGXW23": hit})) as c:
            return await Resolver(c, verify=verify).published_version(
                title="Segment Anything", arxiv_id="2304.02643", authors=["Alexander Kirillov"])
    res = run(go())
    assert asked and res.status == "confirmed" and res.target["dblp_key"] == "conf/iccv/KirillovMRMRGXW23"


def test_a_recheck_during_an_outage_keeps_the_earlier_answer(tmp_path):
    L = Library(tmp_path)
    p = preprint(L, HIGGS, "1207.7214", ["G. Aad"])
    assert check(L, p)["bib"]["published"]["status"] == "confirmed"
    pub = check(L, p, fake=FakeDblp(down=True), down={"arxiv", "crossref"})["bib"]["published"]
    assert pub["status"] == "confirmed" and pub["target"]["doi"] == "10.1016/j.physletb.2012.08.020"
    assert sources(pub)[:3] == [("dblp", "failed", ""), ("arxiv", "failed", ""), ("crossref", "failed", "")]
    assert pub["rechecked_at"] >= pub["checked_at"]
    # a recheck in which every source answered replaces it (here: same evidence again)
    assert check(L, p)["bib"]["published"].get("rechecked_at") is None


def test_only_a_switch_from_the_preprint_marks_the_entry_confirmed(tmp_path):
    from snowlit.bib.resolver import Resolved
    L = Library(tmp_path)  # a paper resolved straight to a record (here a Crossref preprint server's posted-content)
    p = L.create_paper({"title": "x"}, None)
    rec = {"type": "misc", "title": "A bioRxiv paper", "authors": ["A B"], "year": "2024", "doi": "10.1101/x"}
    m = bib_store.apply_resolved(L, CFG, p, Resolved(rec, "doi", "https://doi.org/10.1101/x"))
    assert m["bib"].get("published") is None
    m = bib_store.apply_resolved(L, CFG, L.get(p["id"]), Resolved(rec, "doi", "https://doi.org/10.1101/x"))
    assert L.get(p["id"])["bib"].get("published") is None


def test_own_doi_unknown_to_crossref_does_not_hide_a_relation(tmp_path):
    async def go():
        async with live_client() as c:  # 10.5281/... is not Crossref's: 404
            return await Resolver(c).published_version(title=NNMPO, arxiv_id="2410.23858", doi="10.5281/zenodo.1",
                                                       authors=["Kentaro Hino"])
    res = run(go())
    assert res.status == "candidate" and ("crossref", "found", "has-preprint") in sources(res.as_dict())
    assert ("crossref", "failed", "") not in sources(res.as_dict())


def test_is_preprint_of_on_a_crossref_preprint(tmp_path):
    """A preprint with its own Crossref DOI (posted-content) that names its published version."""
    work = {"status": "ok", "message": {"DOI": "10.1101/2024.01.01.000001", "type": "posted-content",
                                         "title": [NNMPO], "relation": {"is-preprint-of": [
                                             {"id-type": "doi", "id": "10.1103/physrevresearch.7.023217",
                                              "asserted-by": "subject"}]}}}
    LIVE["crossref"]["10.1101/2024.01.01.000001"] = work
    try:
        async def go():
            async with live_client() as c:
                return await Resolver(c).published_version(title=NNMPO, doi="10.1101/2024.01.01.000001",
                                                           authors=["Kentaro Hino"])
        res = run(go())
    finally:
        del LIVE["crossref"]["10.1101/2024.01.01.000001"]
    d = res.as_dict()
    assert ("crossref", "found", "is-preprint-of") in sources(d) and res.status == "candidate"
    assert res.target["doi"] == "10.1103/physrevresearch.7.023217" and res.target["checked"] == "agrees"


def test_a_verifier_accepted_match_says_so(tmp_path):
    from tests.test_core import SAM_ICCV
    hit = dict(SAM_ICCV, title="Segment Anything Model")  # grey zone: no code match

    async def verify(ours, h):
        return 0.97

    async def go():
        async with live_client(fake=FakeDblp({"conf/iccv/KirillovMRMRGXW23": hit})) as c:
            return await Resolver(c, verify=verify, verify_name="OpenRouter Decisions, ~typesafe/jev-latest"
                                  ).published_version(title="Segment Anything", arxiv_id="2304.02643",
                                                      authors=["Alexander Kirillov"])
    d = run(go()).as_dict()
    ev = next(s for s in d["sources"] if s["source"] == "dblp")
    assert ev["kind"] == "dblp_verified" and ev["p"] == 0.97 and ev["verifier"].endswith("jev-latest")
    assert d["status"] == "confirmed" and d["target"]["jev_p"] == 0.97


def test_the_service_names_the_decision_model():
    cfg = {"jev": {"enabled": True, "verify_bib": True, "model": "~typesafe/jev-latest"}}
    assert service.make_resolver(cfg, None).verify_name == "OpenRouter Decisions, ~typesafe/jev-latest"


DEEPLAB = ("DeepLab: Semantic Image Segmentation with Deep Convolutional Nets, Atrous Convolution, and "
           "Fully Connected CRFs")


def corr_preprint(L, title, arxiv_id, authors):
    """A paper with no arXiv id of its own (a PDF without the arXiv stamp) whose entry is dblp's CoRR record."""
    p = L.create_paper({"title": title, "authors": authors}, None)
    rec = {"type": "article", "title": title, "authors": authors, "year": "2016", "journal": "CoRR",
           "volume": f"abs/{arxiv_id}", "eprint": arxiv_id, "doi": f"10.48550/ARXIV.{arxiv_id}",
           "dblp_key": f"journals/corr/abs-{arxiv_id.replace('.', '-')}", "source": "dblp", "informal": True}
    raw = f"@article{{x, title={{{title}}}, author={{{' and '.join(authors)}}}, journal={{CoRR}}, year={{2016}}}}"
    bib_store._apply(L, CFG, p, raw, "dblp", is_preprint=True, record=rec,
                     source_url=f"https://dblp.org/rec/{rec['dblp_key']}")
    return L.save_meta(p)


def test_a_preprint_entry_without_an_own_arxiv_id_still_asks_arxiv_about_it(tmp_path):
    # the entry is the CoRR record of arXiv 1606.00915; arXiv's comment says where it was accepted
    L = Library(tmp_path)
    p = corr_preprint(L, DEEPLAB, "1606.00915", ["Liang-Chieh Chen", "George Papandreou"])
    assert not p.get("arxiv_id") and service.preprint_arxiv_id(p) == "1606.00915"
    log = []
    pub = check(L, p, log=log)["bib"]["published"]
    assert pub["status"] == "candidate" and pub["stage"] == "accepted"
    assert {s for s, a, _ in sources(pub)} == {"dblp", "arxiv", "crossref"}
    assert any("id_list=1606.00915" in u for u in log)
    assert not L.get(p["id"]).get("arxiv_id")  # asked about, never stored as the paper's own


def test_check_all_fetches_arxiv_for_a_preprint_entry_without_an_own_id(tmp_path):
    L = Library(tmp_path)
    p = corr_preprint(L, DEEPLAB, "1606.00915", ["Liang-Chieh Chen", "George Papandreou"])
    assert run(service.check_all_upgrades(L, CFG, client=live_client())) == 1
    assert L.get(p["id"])["bib"]["published"]["stage"] == "accepted"


def test_preprint_arxiv_id_comes_only_from_the_paper_or_its_preprint_entry():
    assert service.preprint_arxiv_id({"arxiv_id": "2304.02643"}) == "2304.02643"
    assert service.preprint_arxiv_id({"doi": "10.48550/arXiv.2605.02167"}) == "2605.02167"
    rec = {"bib": {"is_preprint": True, "record": {"volume": "abs/2605.02167", "journal": "CoRR"}}}
    assert service.preprint_arxiv_id(rec) == "2605.02167"
    published = {"bib": {"is_preprint": False, "record": {"eprint": "2605.02167"}}}
    assert service.preprint_arxiv_id(published) == ""
    assert service.preprint_arxiv_id({"doi": "10.1109/CVPR.2016.90"}) == ""

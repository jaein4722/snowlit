"""What a paper is (identity.json) is not what we matched to it: a taken record's DOI never becomes the paper's own
DOI, and only the paper's own DOI anchors a lookup. GAN (arXiv 1406.2661) is the case: dblp's CACM 2020 article
carries DOI 10.1145/3422622, and taking it used to make every later lookup start "from the paper's own DOI"."""
import asyncio
import json
import os
import stat

import httpx
import pymupdf

from snowlit import service
from snowlit.bib import bib_store
from snowlit.bib.resolver import Resolver
from snowlit.storage import Library
from tests.dblp_fake import FakeDblp, client, replay
from tests.test_versions import GAN_AUTHORS, lookup

CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True, "jev": {"enabled": False}}
CACM_DOI = "10.1145/3422622"


def run(coro):
    return asyncio.run(coro)


def gan(L: Library, **extra) -> dict:
    """GAN as an arXiv import creates it: arXiv gives no DOI for it."""
    return L.create_paper({"title": "Generative Adversarial Networks", "authors": GAN_AUTHORS, "year": "2014",
                           "arxiv_id": "1406.2661", "url": "https://arxiv.org/abs/1406.2661",
                           "id_from": {"arxiv_id": "import"}} | extra, None)


def take_cacm(L: Library, p: dict) -> dict:
    res, _ = lookup("1406.2661")
    assert res.record["doi"] == CACM_DOI
    service.apply_resolved(L, CFG, p, res)
    return L.save_meta(p)


def test_a_taken_record_s_doi_stays_in_the_record(tmp_path):
    L = Library(tmp_path)
    p = take_cacm(L, gan(L))
    ident = bib_store.read_identity(L, p["id"])
    assert ident["doi"] == "" and ident["from"] == {"arxiv_id": "import"}
    assert bib_store.read_core(L, p["id"])["record"]["doi"] == CACM_DOI
    assert L.get(p["id"])["doi"] == "" and bib_store.own_doi(L.get(p["id"])) == ""


def test_looking_up_again_does_not_start_from_the_record_s_doi(tmp_path):
    L = Library(tmp_path)
    p = take_cacm(L, gan(L))
    log: list = []

    async def again():
        async with replay("versions_live.json", log=log) as c:
            return await service.resolve_bib(L, CFG, p["id"], client=c)
    m = run(again())
    assert not any("sparql" in u and "3422622" in u for u in log)  # no lookup by the CACM DOI
    assert m["bib"]["match"]["found_by"] == "title"  # not "doi": the title search, with its candidate list
    assert {c["key"] for c in m["bib"]["match"]["considered"]} >= {"journals/corr/GoodfellowPMXWOCB14"}


def test_the_user_s_pick_does_not_bring_the_old_doi_back(tmp_path):
    L = Library(tmp_path)
    p = take_cacm(L, gan(L))
    nips = FakeDblp({"conf/nips/GoodfellowPMXWOCB14": {"title": "Generative Adversarial Nets", "year": "2014",
                                                        "venue": "NIPS", "authors": GAN_AUTHORS}})

    async def pick():
        async with client(nips) as c:
            return await service.apply_dblp_key(L, CFG, p["id"], "conf/nips/GoodfellowPMXWOCB14", client=c)
    m = run(pick())
    assert m["bib"]["record"]["dblp_key"] == "conf/nips/GoodfellowPMXWOCB14"
    assert bib_store.read_identity(L, p["id"])["doi"] == "" and service.paper_doi(L, L.get(p["id"])) == ""


def test_the_paper_s_own_doi_says_where_it_came_from(tmp_path):
    L = Library(tmp_path)
    p = gan(L)
    bib_store.set_identifiers(L, p, source="user", doi="10.5555/own")
    assert bib_store.read_identity(L, p["id"])["from"] == {"arxiv_id": "import", "doi": "user"}
    assert service.paper_doi(L, L.get(p["id"])) == "10.5555/own"
    bib_store.set_identifiers(L, L.get(p["id"]), source="user", doi="")  # taken back
    assert bib_store.read_identity(L, p["id"])["from"] == {"arxiv_id": "import"}
    meta = L.get(p["id"])
    bib_store.apply_paste(L, CFG, meta, bib_store.UserPaste("@misc{x, title={GAN}, author={A B}, year={2014}, doi={10.5555/pasted}}"))
    assert bib_store.read_identity(L, p["id"])["from"]["doi"] == "paste"
    try:
        bib_store.set_identifiers(L, L.get(p["id"]), source="record", doi="10.1/x")
        assert False, "a record is not a source of the paper's own identifiers"
    except ValueError:
        pass


# ---- identity.json written before 0.3.0 (no `from`): read as it is, never rewritten on read ----

def legacy(L: Library, p: dict, doi: str) -> bytes:
    """Make identity.json look like 0.2 wrote it: the DOI there, and no word on where it came from."""
    path = L.pdir(p["id"]) / "identity.json"
    ident = json.loads(path.read_text(encoding="utf-8"))
    ident.pop("from", None)
    ident["doi"] = doi
    os.chmod(path, stat.S_IWUSR | stat.S_IRUSR)
    path.write_text(json.dumps(ident), encoding="utf-8")
    os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    L.forget(p["id"])
    return path.read_bytes()


def test_an_old_doi_copied_from_the_taken_record_is_not_the_paper_s(tmp_path):
    L = Library(tmp_path)
    p = take_cacm(L, gan(L))
    legacy(L, p, CACM_DOI)
    meta = L.get(p["id"])
    assert meta["doi"] == CACM_DOI and meta["id_from"] is None
    assert bib_store.own_doi(meta) == "" and service.paper_doi(L, meta) == ""
    log: list = []

    async def again():
        async with replay("versions_live.json", log=log) as c:
            return await service.resolve_bib(L, CFG, p["id"], client=c)
    m = run(again())
    assert not any("sparql" in u and "3422622" in u for u in log) and m["bib"]["match"]["found_by"] == "title"
    # saving the identifiers form sends the old DOI back unchanged: it doesn't become the user's
    bib_store.set_identifiers(L, L.get(p["id"]), source="user", arxiv_id="1406.2661", doi=CACM_DOI)
    assert service.paper_doi(L, L.get(p["id"])) == ""
    # the writes since keep saying nothing about where that DOI came from
    assert "from" not in json.loads((L.pdir(p["id"]) / "identity.json").read_text(encoding="utf-8"))


def test_an_old_doi_shown_by_code_stays_the_paper_s(tmp_path):
    L = Library(tmp_path)
    # imported by that DOI
    p = L.create_paper({"doi": CACM_DOI, "url": f"https://doi.org/{CACM_DOI}"}, None)
    legacy(L, p, CACM_DOI)
    assert bib_store.own_doi(L.get(p["id"])) == CACM_DOI
    # no record of the paper ever had it
    q = take_cacm(L, gan(L))
    legacy(L, q, "10.5555/other")
    assert bib_store.own_doi(L.get(q["id"])) == "10.5555/other"
    # the record has it, but so does the paper's own PDF
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 90), "Generative Adversarial Networks", fontsize=20)
    page.insert_text((72, 140), f"DOI: {CACM_DOI}", fontsize=9)
    r = take_cacm(L, gan(L))
    L.attach_pdf(r["id"], doc.tobytes())
    legacy(L, r, CACM_DOI)
    meta = L.get(r["id"])
    assert bib_store.own_doi(meta) == "" and service.paper_doi(L, meta) == CACM_DOI


# ---- the paper's own title: lookups search with it, not with the title of the record we took ----

def pick_nips(L: Library, p: dict) -> dict:
    nips = FakeDblp({"conf/nips/GoodfellowPMXWOCB14": {"title": "Generative Adversarial Nets", "year": "2014",
                                                        "venue": "NIPS", "authors": GAN_AUTHORS}})

    async def pick():
        async with client(nips) as c:
            return await service.apply_dblp_key(L, CFG, p["id"], "conf/nips/GoodfellowPMXWOCB14", client=c)
    return run(pick())


def relookup(L: Library, p: dict, log: list) -> dict:
    # from scratch: a plain "Look up again" keeps the record the user picked (bib_store.pinned) and writes nothing
    async def again():
        async with replay("versions_live.json", log=log) as c:
            return await service.resolve_bib(L, CFG, p["id"], client=c, fresh=True)
    return run(again())


def searched_titles(log: list) -> set[str]:
    import re
    from urllib.parse import unquote_plus
    return {m.group(1) for u in log if "contains-word" in unquote_plus(u)
            for m in [re.search(r'contains-word "([^"]*)"', unquote_plus(u))] if m}


def test_after_picking_nips_a_new_lookup_searches_with_the_paper_s_own_title(tmp_path):
    L = Library(tmp_path)
    p = gan(L, id_title="Generative Adversarial Networks",
            id_from={"arxiv_id": "import", "title": "arxiv"})
    m = pick_nips(L, p)
    assert m["title"] == "Generative Adversarial Nets"  # shown: the entry's title
    assert bib_store.read_identity(L, p["id"])["title"] == "Generative Adversarial Networks"
    log: list = []
    m = relookup(L, p, log)
    assert searched_titles(log) == {"generative adversarial networks"}  # never "... nets", our own pick
    assert m["bib"]["match"]["title_from"] == "arxiv"
    assert not any("export.arxiv.org" in u for u in log)  # its own title is kept: arXiv isn't asked for it


def test_a_paper_from_before_0_3_searches_with_its_arxiv_title(tmp_path):
    L = Library(tmp_path)
    p = pick_nips(L, gan(L))  # no title of its own in identity.json, as 0.2 wrote it
    assert L.get(p["id"])["id_title"] == "" and "title" not in bib_store.read_identity(L, p["id"])
    log: list = []
    m = relookup(L, p, log)
    assert any("export.arxiv.org" in u for u in log)  # arXiv asked for the paper's title
    assert searched_titles(log) == {"generative adversarial networks"}
    assert m["bib"]["match"]["title_from"] == "arxiv"
    ident = json.loads((L.pdir(p["id"]) / "identity.json").read_text(encoding="utf-8"))
    assert "title" not in ident and ident["arxiv_id"] == "1406.2661"  # still says nothing it can't show


def test_without_an_arxiv_id_or_when_arxiv_is_down_the_stored_title_is_used(tmp_path):
    L = Library(tmp_path)
    p = pick_nips(L, L.create_paper({"title": "Generative Adversarial Networks", "authors": GAN_AUTHORS}, None))
    meta = L.get(p["id"])

    async def title_of(m, down=False):
        def handler(req):
            return httpx.Response(503) if down else httpx.Response(404)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await service.paper_title(m, Resolver(c))
    assert run(title_of(meta))[:2] == ("Generative Adversarial Nets", "stored")
    q = pick_nips(L, gan(L))
    assert run(title_of(L.get(q["id"]), down=True))[:2] == ("Generative Adversarial Nets", "stored")


def test_a_title_the_user_enters_is_the_paper_s_own(tmp_path):
    L = Library(tmp_path)
    p = pick_nips(L, gan(L))
    meta = L.get(p["id"])
    bib_store.set_identifiers(L, meta, source="user", title="Generative Adversarial Networks")
    meta = L.get(p["id"])
    assert meta["id_title"] == "Generative Adversarial Networks" and meta["id_from"]["title"] == "user"
    assert meta["title"] == "Generative Adversarial Nets"  # the display still follows the entry
    assert run(service.paper_title(meta, None))[:2] == ("Generative Adversarial Networks", "user")


def test_the_editor_sends_the_paper_s_own_title_back_without_taking_it_over(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from snowlit import server
    L = Library(tmp_path / "lib")
    p = gan(L, id_title="Generative Adversarial Networks", id_from={"arxiv_id": "import", "title": "arxiv"})
    pick_nips(L, p)
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    shown = tc.get(f"/api/papers/{p['id']}").json()
    assert shown["title"] == "Generative Adversarial Nets" and shown["id_title"] == "Generative Adversarial Networks"
    tc.patch(f"/api/papers/{p['id']}", json={"title": shown["id_title"], "arxiv_id": "1406.2661", "doi": ""})
    m = L.get(p["id"])
    assert m["title"] == "Generative Adversarial Nets" and m["id_from"]["title"] == "arxiv"  # nothing changed
    tc.patch(f"/api/papers/{p['id']}", json={"title": "Generative Adversarial Networks (GANs)"})
    m = L.get(p["id"])
    assert m["id_title"] == "Generative Adversarial Networks (GANs)" and m["id_from"]["title"] == "user"


# ---- a published version found for other identifiers is never applied to this paper ----

def preprint_with_published(L: Library) -> dict:
    """Paper A, an arXiv preprint, whose published version was found (a DOI target)."""
    from snowlit.bib.resolver import PublishedCheck, Resolved
    p = gan(L)
    rec = {"type": "misc", "title": "Generative Adversarial Networks", "authors": GAN_AUTHORS, "year": "2014",
           "eprint": "1406.2661", "url": "https://arxiv.org/abs/1406.2661", "source": "arxiv"}
    bib_store.apply_resolved(L, CFG, p, Resolved(rec, "arxiv", "https://arxiv.org/abs/1406.2661", True))
    L.save_meta(p)
    meta = L.get(p["id"])
    meta["bib"]["candidate"] = {"key": "conf/x/A", "title": "Paper A elsewhere"}
    L.save_meta(meta)
    check = PublishedCheck("confirmed", "vor", {"doi": "10.5555/paper-a", "title": "Paper A published"}, (), 1.0)
    bib_store.record_published(L, L.get(p["id"]), check)
    meta = L.get(p["id"])
    assert meta["bib"]["published"]["target"]["doi"] == "10.5555/paper-a"
    return meta


def test_changing_the_identifiers_drops_what_was_found_for_the_old_ones(tmp_path):
    L = Library(tmp_path)
    meta = preprint_with_published(L)
    bib_store.set_identifiers(L, meta, source="user", arxiv_id="1701.07875", title="Paper B")
    meta = L.get(meta["id"])
    assert not meta["bib"].get("published") and not meta["bib"].get("candidate")
    try:
        run(service.apply_published(L, CFG, meta["id"]))
        raise AssertionError("applied a published version found for other identifiers")
    except ValueError:
        pass
    assert L.get(meta["id"])["bib"]["record"]["eprint"] == "1406.2661"  # entry untouched


def test_the_same_identifiers_sent_back_keep_the_answer(tmp_path):
    L = Library(tmp_path)
    meta = preprint_with_published(L)
    bib_store.set_identifiers(L, meta, source="user", arxiv_id="1406.2661", doi="")
    assert L.get(meta["id"])["bib"]["published"]["target"]["doi"] == "10.5555/paper-a"


def test_a_published_version_checked_for_other_identifiers_is_refused(tmp_path, monkeypatch):
    L = Library(tmp_path)
    meta = preprint_with_published(L)
    assert meta["bib"]["published"]["of"]["arxiv_id"] == "1406.2661"
    get = L.get
    monkeypatch.setattr(L, "get", lambda pid: get(pid) | {"arxiv_id": "1701.07875"})  # changed behind its back
    try:
        run(service.apply_published(L, CFG, meta["id"]))
        raise AssertionError("applied a published version checked for other identifiers")
    except ValueError as e:
        assert "earlier identifiers" in str(e) or "이전 식별자" in str(e)

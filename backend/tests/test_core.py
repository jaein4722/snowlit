import asyncio
import json

import httpx
import pymupdf
import pytest

from snowlit.bib.bibtex import make_key, parse_entry, protect_title, set_key
from snowlit.bib.resolver import Resolver, find_arxiv_id, find_doi, pretty
from snowlit.pdftext import sniff
from snowlit.storage import Library
from snowlit.bib import bib_store
from snowlit import service
from tests.dblp_fake import FakeDblp, client as dclient

DBLP_SAM = """@inproceedings{DBLP:conf/iccv/KirillovMRMRGXW23,
  author       = {Alexander Kirillov and
                  Eric Mintun and
                  Nikhila Ravi},
  title        = {Segment Anything},
  booktitle    = {{IEEE/CVF} International Conference on Computer Vision, {ICCV} 2023,
                  Paris, France, October 1-6, 2023},
  pages        = {3992--4003},
  publisher    = {{IEEE}},
  year         = {2023},
  doi          = {10.1109/ICCV51070.2023.00371}
}"""

DBLP_CORR = """@article{DBLP:journals/corr/abs-2304-02643,
  author       = {Alexander Kirillov and Eric Mintun},
  title        = {Segment Anything},
  journal      = {CoRR},
  volume       = {abs/2304.02643},
  year         = {2023}
}"""

ARXIV_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<title>Segment Anything</title><summary>We introduce SA.</summary>
<published>2023-04-05T17:59:46Z</published>
<author><name>Alexander Kirillov</name></author><author><name>Eric Mintun</name></author>
</entry></feed>"""


SAM_ICCV = {"title": "Segment Anything", "type": "Inproceedings", "year": "2023", "venue": "ICCV",
            "authors": ["Alexander Kirillov", "Eric Mintun", "Nikhila Ravi"], "pages": "3992-4003",
            "procTitle": "IEEE/CVF International Conference on Computer Vision, ICCV 2023, Paris, France, October 1-6, 2023",
            "doi": "10.1109/ICCV51070.2023.00371", "procPub": "IEEE"}
SAM_CORR = {"title": "Segment Anything", "type": "Article", "year": "2023", "venue": "CoRR", "journal": "CoRR",
            "volume": "abs/2304.02643", "authors": ["Alexander Kirillov", "Eric Mintun"]}


def make_pdf(title="Segment Anything", body="We introduce the Segment Anything project. Our model is promptable.") -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 90), title, fontsize=20)
    p.insert_text((72, 140), "arXiv:2304.02643v1 [cs.CV] 5 Apr 2023", fontsize=8)
    p.insert_text((72, 200), body, fontsize=10)
    p2 = doc.new_page()
    p2.insert_text((72, 90), "Limitations. The model can miss fine structures.", fontsize=10)
    return doc.tobytes()


def mock_client(routes: dict, log: list | None = None):
    def handler(req: httpx.Request):
        url = str(req.url)
        if log is not None:
            log.append(url)
        for k, v in routes.items():
            if k in url:
                status, body = v if isinstance(v, tuple) else (200, v)
                if isinstance(body, (dict, list)):
                    return httpx.Response(status, json=body)
                if isinstance(body, bytes):
                    return httpx.Response(status, content=body)
                return httpx.Response(status, text=body)
        return httpx.Response(404, text="not found")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---------------- bibtex ----------------
def test_parse_and_set_key_is_lossless():
    e = parse_entry(DBLP_SAM)
    assert e.type == "inproceedings" and e.key.startswith("DBLP:")
    assert e.fields["pages"] == "3992--4003"
    raw2 = set_key(DBLP_SAM, "kirillov2023segment")
    assert raw2.replace("kirillov2023segment", "DBLP:conf/iccv/KirillovMRMRGXW23") == DBLP_SAM


def test_make_key():
    e = parse_entry(DBLP_SAM)
    assert make_key(e) == "kirillov2023segment"
    e2 = parse_entry("@article{x, author={M{\\\"u}ller, Hans and B}, title={The {CNN} Way}, year={2020}}")
    assert make_key(e2) == "muller2020cnn"


def test_protect_title():
    raw = "@inproceedings{k, title = {SAM 2: Segment Anything in Images and Videos with ViT and Gaussian {Splatting}}, year={2024}}"
    out = protect_title(raw)
    t = parse_entry(out).fields["title"]
    assert "{SAM}" in t and "{ViT}" in t and "{Gaussian}" in t
    assert "{{Splatting}}" not in t  # already-braced text untouched
    assert "Segment Anything" in t  # normal capitalised words not braced
    # idempotent
    assert protect_title(out) == out


def test_pretty_one_line_crossref():
    one = "@inproceedings{He_2016, title={Deep Residual Learning}, url={http://x.org/a,b}, year={2016}, month=jun}"
    p = pretty(one)
    assert p.splitlines()[0] == "@inproceedings{He_2016,"
    e = parse_entry(p)
    assert e.fields["url"] == "http://x.org/a,b" and e.fields["month"] == "jun"


def test_id_finders():
    assert find_arxiv_id("https://arxiv.org/abs/2304.02643v2") == "2304.02643"
    assert find_arxiv_id("arXiv:2408.00714") == "2408.00714"
    assert find_doi("see https://doi.org/10.1109/CVPR.2016.90.") == "10.1109/CVPR.2016.90"


# ---------------- resolver ----------------
def run(coro):
    return asyncio.run(coro)


def test_resolver_prefers_published_over_corr():
    f = FakeDblp({"journals/corr/abs-2304-02643": SAM_CORR, "conf/iccv/KirillovMRMRGXW23": SAM_ICCV})
    r = run(Resolver(dclient(f)).resolve(title="Segment Anything"))
    assert r.status == "dblp" and not r.is_preprint and r.source_url.endswith("conf/iccv/KirillovMRMRGXW23")
    e = parse_entry(r.bibtex)
    assert e.type == "inproceedings" and e.fields["pages"] == "3992--4003"
    assert e.fields["author"] == "Alexander Kirillov and Eric Mintun and Nikhila Ravi"


def test_resolver_preprint_then_arxiv_fallback():
    c = dclient(FakeDblp({}), {"export.arxiv.org": ARXIV_ATOM})
    r = run(Resolver(c).resolve(title="Segment Anything", arxiv_id="2304.02643"))
    assert r.status == "arxiv" and r.is_preprint
    e = parse_entry(r.bibtex)
    assert e.type == "misc" and e.fields["eprint"] == "2304.02643" and e.fields["archiveprefix"] == "arXiv"


def test_resolver_ambiguous_uses_verifier():
    vid = {**SAM_ICCV, "title": "Segment Anything Model for Videos", "venue": "X"}
    called = []

    async def no(ours, hit):
        called.append(hit["key"])
        return 0.2

    r = Resolver(dclient(FakeDblp({"conf/x/Y23": vid})), verify=no)
    res = run(r.resolve(title="Segment Anything for Video", authors=["Alexander Kirillov"]))
    assert called and res is None and r.candidate["key"] == "conf/x/Y23"

    async def yes(ours, hit):
        return 0.97
    res2 = run(Resolver(dclient(FakeDblp({"conf/x/Y23": vid})), verify=yes).resolve(title="Segment Anything for Video", authors=["Alexander Kirillov"]))
    assert res2 and res2.status == "dblp"


def test_resolver_says_when_the_verifier_could_not_be_asked():
    vid = {**SAM_ICCV, "title": "Segment Anything Model for Videos", "venue": "X"}

    async def down(ours, hit):
        raise RuntimeError("Jev 503: unavailable")
    r = Resolver(dclient(FakeDblp({"conf/x/Y23": vid})), verify=down)
    assert run(r.resolve(title="Segment Anything for Video", authors=["Alexander Kirillov"])) is None
    assert r.candidate["key"] == "conf/x/Y23" and "jev_p" not in r.candidate   # left to the user, no made-up score
    assert [n for n in r.notes if "Jev" in n] and "Jev 503" in r.notes[0]     # "couldn't ask", not "not found"


def test_unknown_doi_is_none():
    c = dclient(FakeDblp({}), {"api.crossref.org/works/10.1/abc": (404, {"status": "not found"}),
                               "api.crossref.org": {"message": {"items": []}}})
    r = Resolver(c)
    assert run(r.resolve(title="Unknown thing", doi="10.1/abc")) is None


# ---------------- storage + service ----------------
CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True, "jev": {"enabled": False},
       "providers": {"echo": {"type": "echo"}}, "features": {k: "echo" for k in ["summary", "explain", "translate", "chat", "highlights"]},
       "answer_language": "한국어", "translate_to": "한국어"}


def test_folders_and_cycles(tmp_path):
    L = Library(tmp_path)
    a = L.create_folder("ICLR 2027")
    b = L.create_folder("related", a["id"])
    with pytest.raises(ValueError):
        L.update_folder(a["id"], parent=b["id"])
    p = L.create_paper({"title": "x", "folders": [b["id"]]}, None)
    assert L.descendants(a["id"]) == {a["id"], b["id"]}
    L.delete_folder(a["id"])
    assert L.get(p["id"])["folders"] == [] and L.folders() == []


def test_import_arxiv_upgrades_to_dblp_and_exports(tmp_path):
    L = Library(tmp_path)
    f = L.create_folder("SAM")
    pdf = make_pdf()
    fake = FakeDblp({"journals/corr/abs-2304-02643": SAM_CORR})
    c = dclient(fake, {"export.arxiv.org": ARXIV_ATOM, "arxiv.org/pdf/2304.02643": pdf})
    meta = run(service.import_query(L, CFG, "https://arxiv.org/abs/2304.02643", f["id"], client=c))
    assert meta["bib"]["status"] == "dblp" and meta["bib"]["is_preprint"]
    assert meta["bib"]["key"] == "kirillov2023segment" and meta["has_pdf"]
    assert parse_entry(meta["bib"]["raw"]).fields["volume"] == "abs/2304.02643"
    # later the ICCV version appears on dblp
    fake.records["conf/iccv/KirillovMRMRGXW23"] = SAM_ICCV
    m2 = run(service.check_upgrade(L, CFG, meta["id"], client=dclient(fake)))
    assert m2["bib"]["published"]["target"]["dblp_key"] == "conf/iccv/KirillovMRMRGXW23"
    assert m2["bib"]["published"]["status"] == "confirmed"
    m3 = run(service.apply_dblp_key(L, CFG, meta["id"], "conf/iccv/KirillovMRMRGXW23", client=dclient(fake)))
    assert not m3["bib"]["is_preprint"] and m3["venue"].startswith("IEEE/CVF International Conference")
    assert [v["record"].get("eprint") for v in m3["bib"]["versions"]] == ["2304.02643"]   # roadmap 7
    out = service.export_bib(L, f["id"])
    e = parse_entry(out)
    assert e.key == "kirillov2023segment" and e.fields["doi"] == "10.1109/ICCV51070.2023.00371"
    # duplicate import is detected
    d = run(service.import_query(L, CFG, "2304.02643", None, client=dclient(fake, {"export.arxiv.org": ARXIV_ATOM})))
    assert d.get("duplicate")


def test_unique_keys(tmp_path):
    L = Library(tmp_path)
    a = L.create_paper({"title": "a"}, None)
    bib_store._apply(L, CFG, a, DBLP_SAM, "dblp"); L.save_meta(a)
    b = L.create_paper({"title": "b"}, None)
    bib_store._apply(L, CFG, b, DBLP_SAM, "dblp"); L.save_meta(b)
    assert {a["bib"]["key"], b["bib"]["key"]} == {"kirillov2023segment", "kirillov2023segmentb"}


def test_upload_pdf_sniffs_arxiv(tmp_path):
    L = Library(tmp_path)
    c = dclient(FakeDblp({}), {"export.arxiv.org": ARXIV_ATOM})
    m = run(service.import_pdf(L, CFG, make_pdf(), None, client=c))
    assert m["arxiv_id"] == "2304.02643" and m["title"] == "Segment Anything"
    assert m["bib"]["status"] == "arxiv"


def test_offline_upload_keeps_the_title_from_page_one(tmp_path):
    """A real arXiv PDF: the margin stamp is the largest text on page 1, set sideways and far down the text
    order. With no network the title and arXiv id come from the PDF, and the lookup says it couldn't ask."""
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((228, 112), "Segment Anything", fontsize=17.2)
    p.insert_text((238, 180), "Meta AI Research, FAIR", fontsize=12)
    p.insert_text((72, 260), "We introduce the Segment Anything project. " * 120, fontsize=10)
    p.insert_text((30, 555), "arXiv:2304.02643v1 [cs.CV] 5 Apr 2023", fontsize=20, rotate=90)

    def offline(req):
        raise httpx.ConnectError("offline", request=req)
    L = Library(tmp_path)
    c = httpx.AsyncClient(transport=httpx.MockTransport(offline))
    m = run(service.import_pdf(L, CFG, doc.tobytes(), None, client=c))
    m = L.get(m["id"])
    assert m["title"] == "Segment Anything" and m["arxiv_id"] == "2304.02643"
    assert m["id_title"] == "Segment Anything" and m["id_from"]["title"] == "pdf"
    assert m["bib"]["lookup_error"]  # "couldn't ask", not "not found"


def test_doi_on_page_one_is_used_only_if_it_is_this_papers(tmp_path):
    """Roadmap 4: a DOI printed on page 1 may be a cited work's (a footnote, "extends [12]")."""
    def pdf(title, doi_line):
        doc = pymupdf.open()
        p = doc.new_page()
        p.insert_text((72, 90), title, fontsize=20)
        p.insert_text((72, 140), "Jane Roe, John Doe", fontsize=10)
        p.insert_text((72, 760), doi_line, fontsize=7)
        return doc.tobytes()
    other = {"message": {"type": "journal-article", "title": ["A Completely Different Paper on Graphs"], "DOI": "10.1000/other",
                         "author": [{"given": "A", "family": "B"}], "issued": {"date-parts": [[2020]]}}}
    mine = {"message": {"type": "journal-article", "title": ["Robust Widgets for Everyone"], "DOI": "10.1000/mine",
                        "author": [{"given": "Jane", "family": "Roe"}], "issued": {"date-parts": [[2021]]}}}
    routes = {"api.crossref.org/works/10.1000/other": other, "api.crossref.org/works/10.1000/mine": mine,
              "api.crossref.org/works/10.1000/gone": (404, {"status": "not found"})}
    for doi_line, kept in [("Code builds on doi:10.1000/other", ""), ("doi:10.1000/mine", "10.1000/mine"),
                           ("doi:10.1000/gone", "")]:
        L = Library(tmp_path / doi_line.split("/")[-1])
        c = dclient(FakeDblp({}), routes)
        m = run(service.import_pdf(L, CFG, pdf("Robust Widgets for Everyone", doi_line), None, client=c))
        assert m.get("doi", "") == kept, doi_line
        if not kept:
            assert m["title"] == "Robust Widgets for Everyone"   # looked up by its title instead


# ---------------- AI features (echo provider) ----------------
def test_highlight_anchoring():
    from snowlit.ai.features import _anchor, _parse_highlights
    pg = ["We introduce the Segment Anything project.\nOur model is promptable.", "Limitations. The model can miss fine structures."]
    txt = json.dumps({"highlights": [
        {"text": "We introduce the Segment Anything project.", "category": "contribution", "page": 9},
        {"text": "This sentence does not exist anywhere in the paper.", "category": "result"},
        {"text": "The model can miss fine structures.", "category": "limitation"}]})
    items = _anchor(_parse_highlights("```json\n" + txt + "\n```"), pg)
    assert [i["page"] for i in items] == [1, 2] and items[1]["category"] == "limitation"


def test_server_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, server
    server._state.clear()
    c = config.load()
    c["providers"]["echo"] = {"type": "echo"}
    c["features"] = {k: "echo" for k in c["features"]}
    config.save(c)
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    assert tc.get("/api/health").json()["ok"]
    f = tc.post("/api/folders", json={"name": "Quantization"}).json()
    L = server.lib()
    p = L.create_paper({"title": "Segment Anything", "folders": [f["id"]]}, make_pdf())
    assert len(tc.get(f"/api/papers?folder={f['id']}").json()) == 1
    assert tc.get(f"/api/papers/{p['id']}/pdf").content[:4] == b"%PDF"
    r = tc.put(f"/api/papers/{p['id']}/bib", json={"raw": DBLP_SAM}).json()
    assert r["bib"]["status"] == "manual" and r["bib"]["key"] == "kirillov2023segment"
    assert "kirillov2023segment" in tc.get(f"/api/export.bib?folder={f['id']}").text
    s3 = tc.post(f"/api/papers/{p['id']}/ai/summary3").json()
    assert s3["text"].startswith("[echo]") and tc.get(f"/api/papers/{p['id']}/ai").json()["summary3"]
    ch = tc.post(f"/api/papers/{p['id']}/chats").json()
    ch2 = tc.post(f"/api/papers/{p['id']}/chats/{ch['id']}", json={"message": "핵심이 뭐야?"}).json()
    assert len(ch2["messages"]) == 2 and ch2["title"] == "핵심이 뭐야?"
    assert tc.post(f"/api/papers/{p['id']}/ai/translate", json={"text": "hello", "page": 1}).status_code == 200
    # remote host without token is refused
    assert TestClient(server.app, base_url="http://192.168.0.5").get("/api/health").status_code == 403
    # settings masks secrets
    st = tc.get("/api/settings").json()
    st["providers"]["openrouter"]["api_key"] = "sk-or-1234567890"
    tc.put("/api/settings", json=st)
    st = tc.get("/api/settings").json()
    assert st["providers"]["openrouter"]["api_key"].startswith("••••")
    st["providers"]["openrouter"]["model"] = "x"
    del st["providers"]["openai"]
    tc.put("/api/settings", json=st)
    loaded = config.load()
    assert loaded["providers"]["openrouter"]["api_key"] == "sk-or-1234567890"
    assert loaded["providers"]["openrouter"]["model"] == "x" and "openai" not in loaded["providers"]


def test_library_search_matches_every_word_without_case_or_accents(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    L = server.lib()
    a = L.create_paper({"title": "Kernel Methods in Machine Learning", "authors": ["Bernhard Schölkopf"],
                        "year": "2008", "doi": "10.1214/009053607000000677", "tags": ["kernels"]}, None)
    b = L.create_paper({"title": "Attention Is All You Need", "authors": ["Ashish Vaswani"], "year": "2017",
                        "arxiv_id": "1706.03762"}, None)
    ids = lambda q: [p["id"] for p in tc.get("/api/papers", params={"q": q}).json()]
    assert ids("scholkopf") == [a["id"]] and ids("SCHÖLKOPF") == [a["id"]]  # case and accents ignored
    assert ids("kernel 2008") == [a["id"]] and ids("kernel 2017") == []  # every word, in any field
    assert ids("1706.03762") == [b["id"]] and ids("10.1214/009053607000000677") == [a["id"]]
    assert ids("kernels") == [a["id"]]  # tags
    assert ids("ＡＴＴＥＮＴＩＯＮ") == [b["id"]]  # full-width letters fold too
    c = L.create_paper({"title": "Straßen in Łódź", "authors": ["Łukasz Weiß"]}, None)
    assert ids("lukasz weiss") == [c["id"]] and ids("strassen lodz") == [c["id"]] and ids("Weiß") == [c["id"]]
    # a preprint's published version: its DOI is in the bibliographic record only
    assert "10.5555/published.1" in server._searchable({"bib": {"record": {"doi": "10.5555/PUBLISHED.1", "eprint": "2401.00001"}}})


def test_token_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setenv("SNOWLIT_TOKEN", "s3cret")
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://homeserver.lan")
    assert tc.get("/api/health").status_code == 401
    assert tc.get("/api/health", headers={"x-snowlit-token": "s3cret"}).status_code == 200
    assert tc.get("/api/health?token=s3cret").status_code == 200
    server._state.clear()


def test_settings_saved_one_key_at_a_time(tmp_path, monkeypatch):
    """The settings screen saves each change on its own: a PUT of one key leaves every other key, and secrets, as they were."""
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://127.0.0.1")
    st = tc.get("/api/settings").json()
    st["providers"]["openrouter"]["api_key"] = "sk-or-1234567890"
    tc.put("/api/settings", json={"providers": st["providers"]})
    before = config.load()
    after = tc.put("/api/settings", json={"bib_authors": "last_first"}).json()
    assert after["bib_authors"] == "last_first"
    assert after["providers"]["openrouter"]["api_key"].startswith("••••")
    loaded = config.load()
    assert loaded == {**before, "bib_authors": "last_first"}
    # a text field sent back whole (its connection list, with the key masked) keeps the key
    after["providers"]["openrouter"]["model"] = "y"
    tc.put("/api/settings", json={"providers": after["providers"]})
    loaded = config.load()
    assert loaded["providers"]["openrouter"]["api_key"] == "sk-or-1234567890" and loaded["providers"]["openrouter"]["model"] == "y"
    server._state.clear()

def test_renamed_connection_keeps_its_key(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, secret_store, server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://127.0.0.1")
    st = tc.get("/api/settings").json()
    st["providers"]["openrouter"]["api_key"] = "sk-or-1234567890"
    st["features"]["chat"] = "openrouter"
    st["jev"]["light"] = "openrouter"
    st = tc.put("/api/settings", json={"providers": st["providers"], "features": st["features"], "jev": st["jev"]}).json()
    assert secret_store.get("config:providers.openrouter.api_key") == "sk-or-1234567890"

    # rename: the UI only has the masked key, and says which connection this was
    ps = dict(st["providers"])
    ps["router"] = {**ps.pop("openrouter"), "renamed_from": "openrouter"}
    st = tc.put("/api/settings", json={"providers": ps}).json()
    loaded = config.load()
    assert "openrouter" not in loaded["providers"] and "renamed_from" not in loaded["providers"]["router"]
    assert loaded["providers"]["router"]["api_key"] == "sk-or-1234567890"
    assert loaded["features"]["chat"] == "router" and loaded["jev"]["light"] == "router"  # features follow
    assert secret_store.get("config:providers.openrouter.api_key") is None  # nothing left under the old name
    assert "renamed_from" not in (tmp_path / "cfg.json").read_text(encoding="utf-8")

    # rename with a new key typed in: the new key wins
    ps = dict(st["providers"])
    ps["router2"] = {**ps.pop("router"), "renamed_from": "router", "api_key": "sk-or-new-0987654321"}
    st = tc.put("/api/settings", json={"providers": ps}).json()
    assert config.load()["providers"]["router2"]["api_key"] == "sk-or-new-0987654321"

    # a plain delete still deletes the key
    ps = dict(st["providers"])
    del ps["router2"]
    tc.put("/api/settings", json={"providers": ps})
    assert "router2" not in config.load()["providers"]
    assert secret_store.get("config:providers.router2.api_key") is None
    server._state.clear()

def test_a_rename_sent_before_the_last_one_was_answered_keeps_the_key(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, secret_store, server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://127.0.0.1")
    st = tc.get("/api/settings").json()
    ps = {**st["providers"], "old": {"type": "openai", "model": "m", "api_key": "sk-old-secret-9999",
                                     "base_url": "https://a.example/v1"}}
    ps = tc.put("/api/settings", json={"providers": ps, "features": {**st["features"], "chat": "old"}}).json()["providers"]
    rest = {k: v for k, v in ps.items() if k != "old"}
    tc.put("/api/settings", json={"providers": {**rest, "new": {**ps["old"], "renamed_from": "old"}}})
    # renamed again before the screen took the answer: it still says the connection was "old"
    tc.put("/api/settings", json={"providers": {**rest, "newer": {**ps["old"], "renamed_from": "old"}}})
    loaded = config.load()
    assert set(loaded["providers"]) == set(rest) | {"newer"}
    assert loaded["providers"]["newer"]["api_key"] == "sk-old-secret-9999"
    assert loaded["features"]["chat"] == "newer"

    # a new connection renamed before it was saved does not take over one deleted in the same update
    rest = {k: v for k, v in config.masked(config.load())["providers"].items() if k != "openai"}
    tc.put("/api/settings", json={"providers": {**rest, "fresh2": {"type": "claude_cli", "command": "claude",
                                                                    "renamed_from": "fresh"}}})
    loaded = config.load()
    assert "openai" not in loaded["providers"] and loaded["providers"]["fresh2"] == {"type": "claude_cli", "command": "claude"}

    # when the update does not say which saved connection it was, nothing is saved and no key is deleted
    two = {k: v for k, v in rest.items() if k not in ("newer", "codex")}
    r = tc.put("/api/settings", json={"providers": {**two, "x": {**ps["old"], "renamed_from": "gone"}}})
    assert r.status_code == 400
    assert config.load()["providers"]["newer"]["api_key"] == "sk-old-secret-9999"
    assert secret_store.get("config:providers.newer.api_key") == "sk-old-secret-9999"
    server._state.clear()


def test_a_connection_moved_to_another_address_drops_its_saved_key(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, secret_store, server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://127.0.0.1")
    ps = tc.get("/api/settings").json()["providers"]
    ps["mine"] = {"type": "openai", "model": "m", "api_key": "sk-mine-1234567890", "base_url": "https://a.example/v1"}
    ps = tc.put("/api/settings", json={"providers": ps}).json()["providers"]
    name = "config:providers.mine.api_key"

    def put(**change):  # save on change: the screen sends the connection back with its key masked
        return tc.put("/api/settings", json={"providers": {**ps, "mine": {**ps["mine"], **change}}}).json()["providers"]
    ps = put(model="m2", base_url="https://a.example/v1/")  # same address: the key stays
    assert config.load()["providers"]["mine"]["api_key"] == "sk-mine-1234567890"
    ps = put(base_url="https://b.example/v1")  # another address: the saved key is not sent there, nor kept
    assert ps["mine"]["api_key"] == "" and config.load()["providers"]["mine"]["api_key"] == ""
    assert secret_store.get(name) is None
    ps = put(base_url="https://c.example/v1", api_key="sk-for-c-0987654321")  # a key typed with the address
    assert config.load()["providers"]["mine"]["api_key"] == "sk-for-c-0987654321"
    ps = put(type="anthropic")  # another kind of service is another address too
    assert config.load()["providers"]["mine"]["api_key"] == ""

    ps = put(type="openai", api_key="sk-mine-1234567890")  # a rename that also moves: no key under either name
    ps = {**{k: v for k, v in ps.items() if k != "mine"},
          "moved": {**ps["mine"], "renamed_from": "mine", "base_url": "https://d.example/v1"}}
    ps = tc.put("/api/settings", json={"providers": ps}).json()["providers"]
    assert config.load()["providers"]["moved"]["api_key"] == "" and secret_store.get(name) is None

    # an "env:" reference is a saved key too: the screen sends it back as it is
    ps = tc.put("/api/settings", json={"providers": {**ps, "openai": {**ps["openai"], "base_url": "https://e.example/v1"}}}).json()["providers"]
    assert ps["openai"]["api_key"] == ""
    server._state.clear()


# ---------------- P0: citation keys are pinned ----------------
SAM2_CORR = """@article{DBLP:journals/corr/abs-2408-00714,
  author       = {Nikhila Ravi and Valentin Gabeur},
  title        = {SAM 2: Segment Anything in Images and Videos},
  journal      = {CoRR},
  volume       = {abs/2408.00714},
  year         = {2024}
}"""
SAM2_ICLR = """@inproceedings{DBLP:conf/iclr/RaviGHHMKRRGMPC25,
  author       = {Nikhila Ravi and Valentin Gabeur},
  title        = {SAM 2: Segment Anything in Images and Videos},
  booktitle    = {The Thirteenth International Conference on Learning Representations, {ICLR} 2025},
  year         = {2025}
}"""


def test_upgrade_keeps_citation_key_and_history(tmp_path):
    """Acceptance: after the published version replaces the preprint, the manuscript's
    \\cite key still works, and the replaced arXiv record is kept."""
    L = Library(tmp_path)
    p = L.create_paper({"title": "SAM 2"}, None)
    bib_store._apply(L, CFG, p, SAM2_CORR, "dblp", "u1", True); L.save_meta(p)
    assert p["bib"]["key"] == "ravi2024sam"
    iclr = {"title": "SAM 2: Segment Anything in Images and Videos", "type": "Inproceedings", "year": "2025",
            "venue": "ICLR", "authors": ["Nikhila Ravi", "Valentin Gabeur"],
            "procTitle": "The Thirteenth International Conference on Learning Representations, ICLR 2025"}
    fake = FakeDblp({"conf/iclr/RaviGHHMKRRGMPC25": iclr})
    m = run(service.apply_dblp_key(L, CFG, p["id"], "conf/iclr/RaviGHHMKRRGMPC25", client=dclient(fake)))
    assert m["bib"]["key"] == "ravi2024sam"          # NOT ravi2025sam
    assert m["year"] == "2025" and not m["bib"]["is_preprint"]
    assert "@inproceedings{ravi2024sam," in service.export_bib(L)
    assert m["bib"]["history"][-1]["raw"].startswith("@article{ravi2024sam")
    # re-resolving later also keeps the key
    m2 = run(service.resolve_bib(L, CFG, p["id"], client=dclient(fake)))
    assert m2["bib"]["key"] == "ravi2024sam"


def test_manual_paste_key_policy_and_rename(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    bib_store._apply(L, CFG, p, DBLP_SAM, "dblp"); L.save_meta(p)
    # paste without "use pasted key": current key stays
    bib_store._apply(L, CFG, p, set_key(DBLP_SAM, "mykey"), "manual"); L.save_meta(p)
    assert p["bib"]["key"] == "kirillov2023segment"
    # paste with "use pasted key"
    bib_store._apply(L, CFG, p, set_key(DBLP_SAM, "sam_iccv"), "manual", key_from_raw=True); L.save_meta(p)
    assert p["bib"]["key"] == "sam_iccv"
    # explicit rename, uniqueness and charset are enforced
    q = L.create_paper({"title": "y"}, None)
    bib_store._apply(L, CFG, q, SAM2_CORR, "dblp"); L.save_meta(q)
    with pytest.raises(ValueError):
        service.rename_key(L, q["id"], "sam_iccv")
    with pytest.raises(ValueError):
        service.rename_key(L, q["id"], "bad key")
    r = service.rename_key(L, q["id"], "sam2")
    assert r["bib"]["key"] == "sam2" and r["bib"]["raw"].startswith("@article{sam2,")
    assert r["bib"]["key_history"][-1] == {"from": "ravi2024sam", "to": "sam2", "at": r["bib"]["key_history"][-1]["at"]}


def test_validation_rejects_incomplete_entries(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    with pytest.raises(ValueError, match="booktitle"):
        bib_store._apply(L, CFG, p, "@inproceedings{k, author={A}, title={T}, year={2020}}", "manual")
    assert p["bib"]["raw"] == ""  # nothing stored


def test_atomic_write_retries_while_the_file_is_held(tmp_path, monkeypatch):
    from snowlit import storage
    real, calls = storage.os.replace, []

    def held(src, dst):
        calls.append(dst)
        if len(calls) < 3:
            raise PermissionError("in use by the sync app")
        real(src, dst)

    monkeypatch.setattr(storage.os, "replace", held)
    monkeypatch.setattr(storage.time, "sleep", lambda s: None)
    target = tmp_path / "meta.json"
    storage.atomic_write_json(target, {"a": 1})
    assert storage.read_json(target) == {"a": 1} and len(calls) == 3
    assert not list(tmp_path.glob(".*.tmp"))


def test_atomic_write_gives_up_and_cleans_up(tmp_path, monkeypatch):
    import pytest
    from snowlit import storage

    def held(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(storage.os, "replace", held)
    monkeypatch.setattr(storage.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        storage.atomic_write_json(tmp_path / "meta.json", {"a": 1})
    assert not list(tmp_path.glob(".*.tmp"))


def test_start_detects_a_running_server(monkeypatch):
    import socket
    from snowlit import server
    with socket.socket() as s:  # a free port: nothing is listening
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    assert server._running(f"http://127.0.0.1:{free}") is None
    with socket.socket() as busy:  # something that is not Snowlit holds the port
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        assert server._running(f"http://127.0.0.1:{port}") is False


def test_pdf_worker_ignores_system_mime_type(monkeypatch):
    """A Windows file association can make browsers reject the PDF.js module worker."""
    import mimetypes
    from fastapi.testclient import TestClient
    from snowlit import server

    worker = next((server.WEB_DIR / "assets").glob("pdf.worker*.mjs"))
    mimetypes.guess_type(worker.name)  # load the system mappings before overriding one
    monkeypatch.setitem(mimetypes.types_map, ".mjs", "text/plain")
    r = TestClient(server.app, base_url="http://localhost").get("/assets/" + worker.name)
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] == "text/javascript"
    assert r.content == worker.read_bytes()


def test_index_is_revalidated(tmp_path, monkeypatch):
    """After an update the browser must fetch the new index.html (new asset names), not a cached old one."""
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    r = TestClient(server.app, base_url="http://localhost").get("/")
    if r.status_code == 200 and "text/html" in r.headers.get("content-type", ""):
        assert r.headers.get("cache-control") == "no-cache"
    server._state.clear()


def test_an_arxiv_import_paces_its_pdf_request_like_every_arxiv_request(tmp_path, _paced_without_waiting):
    clock = _paced_without_waiting
    asked = []  # (url, fake time) of every arXiv request
    inner = dclient(FakeDblp({"journals/corr/abs-2304-02643": SAM_CORR}),
                    {"export.arxiv.org": ARXIV_ATOM, "arxiv.org/pdf/2304.02643": make_pdf()})

    async def handler(req):
        if "arxiv.org" in req.url.host:
            asked.append((str(req.url), clock["t"]))
        return await inner._transport.handle_async_request(req)
    c = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    run(service.import_query(Library(tmp_path), CFG, "2304.02643", None, client=c))
    times = [t for _, t in asked]
    assert len(times) == 2 and times[1] - times[0] >= 3.0, asked


def test_a_pasted_entry_shows_its_authors_and_title_like_a_fetched_record(tmp_path):
    """Display fields from a pasted entry: Unicode letters and "First Last", the form dblp, Crossref and arXiv give."""
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    raw = ('@misc{kim,\n  title = {{\\"U}ber eine kleine Arbeit in {K}{\\"o}ln},\n'
           '  author = {M{\\"u}ller, J{\\"u}rgen and van der Berg, Jr, Anna and Wei{\\ss}, Jan},\n  year = {2020}\n}')
    bib_store._apply(L, CFG, p, raw, "manual"); L.save_meta(p)
    m = L.get(p["id"])
    assert m["title"] == "Über eine kleine Arbeit in Köln"
    assert m["authors"] == ["Jürgen Müller", "Anna van der Berg Jr", "Jan Weiß"]


def small_caps_title_pdf() -> bytes:
    """Page 1 of an ICLR-style paper: the title in small caps, each word's initial at 17.2pt and the rest at
    13.8pt, one word per line where it wraps; a 10pt header above and the authors below."""
    doc = pymupdf.open()
    p = doc.new_page()

    def line(y, parts):
        x = 150
        for t, s in parts:
            p.insert_text((x, y), t, fontsize=s)
            x += pymupdf.get_text_length(t, fontsize=s)
    line(90, [("Published as a conference paper at ICLR 2026", 10)])
    line(120, [("D", 17.2), ("ECOMPOSING", 13.8)])
    line(138, [("MULTIMODAL", 13.8)])
    line(156, [("WITH ", 13.8), ("G", 17.2), ("ROUP", 13.8), ("-", 17.2), ("SPARSE", 13.8)])
    line(190, [("Ada Lovelace", 10)])
    p.insert_text((72, 300), "We decompose embedding spaces. " * 40, fontsize=10)
    return doc.tobytes()


def test_a_small_caps_title_is_read_whole(tmp_path):
    f = tmp_path / "p.pdf"
    f.write_bytes(small_caps_title_pdf())
    assert sniff(f)["title"] == "DECOMPOSING MULTIMODAL WITH GROUP-SPARSE"


def test_an_unresolved_paper_from_before_0_3_searches_with_the_title_its_pdf_shows_now(tmp_path):
    # its stored title came from an older reading of the PDF that lost the small-caps initials
    L = Library(tmp_path)
    p = L.create_paper({"title": "ECOMPOSING MULTIMODAL"}, small_caps_title_pdf())
    p["bib"] = {"status": "unresolved"}
    L.save_meta(p)
    r = Resolver(httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(404))))
    assert run(service.paper_title(L.get(p["id"]), r, lib=L)) == ("DECOMPOSING MULTIMODAL WITH GROUP-SPARSE", "pdf", None)
    assert run(service.paper_title(L.get(p["id"]), r))[1] == "stored"  # without the library, as before
    p = L.get(p["id"])
    p["title"] = "Multimodal SAE decomposition"  # a title the user typed is not an older reading of the PDF
    assert run(service.paper_title(p, r, lib=L)) == ("Multimodal SAE decomposition", "stored", None)
    p["title"] = "ECOMPOSING MULTIMODAL"
    p["bib"] = {"status": "dblp"}  # a resolved paper keeps searching with its stored title
    assert run(service.paper_title(p, r, lib=L))[1] == "stored"

"""Which dblp record is a preprint's published version: author lists, records whose title changed, and more than
one record that could be it (docs/BIB_GUARDRAILS.md)."""
import asyncio
import json

from snowlit.bib.resolver import Resolver
from tests.dblp_fake import FakeDblp, client, replay

GAN_FEED = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom"><entry>
<id>http://arxiv.org/abs/1406.2661v1</id><published>2014-06-10T18:58:17Z</published>
<title>Generative Adversarial Networks</title><summary>x</summary>
<author><name>Ian J. Goodfellow</name></author><author><name>Jean Pouget-Abadie</name></author>
<author><name>Mehdi Mirza</name></author><author><name>Bing Xu</name></author>
<author><name>David Warde-Farley</name></author><author><name>Sherjil Ozair</name></author>
<author><name>Aaron Courville</name></author><author><name>Yoshua Bengio</name></author>
</entry></feed>"""
GAN_AUTHORS = ["Ian J. Goodfellow", "Jean Pouget-Abadie", "Mehdi Mirza", "Bing Xu", "David Warde-Farley",
               "Sherjil Ozair", "Aaron C. Courville", "Yoshua Bengio"]


def run(coro):
    return asyncio.run(coro)


def test_an_arxiv_id_alone_still_compares_author_lists():
    """resolve(arxiv_id=...) takes the authors from arXiv, so a same-title paper by other people is never offered."""
    fake = FakeDblp({
        "journals/corr/GoodfellowPMXWOCB14": {"title": "Generative Adversarial Networks", "type": "Article",
                                              "year": "2014", "venue": "CoRR", "authors": GAN_AUTHORS},
        "journals/corr/abs-2203-00667": {"title": "Generative Adversarial Networks", "type": "Article",
                                         "year": "2022", "venue": "CoRR", "authors": ["Gilad Cohen", "Raja Giryes"]},
    })

    async def go():
        async with client(fake, routes={"export.arxiv.org": GAN_FEED}) as c:
            r = Resolver(c)
            return await r.resolve(arxiv_id="1406.2661"), r
    res, r = run(go())
    assert "Goodfellow" in r.ours["authors"] and r.ours["year"] == "2014"
    assert res.record["dblp_key"] == "journals/corr/GoodfellowPMXWOCB14" and res.is_preprint
    assert r.candidate is None  # was the 2022 paper by Cohen and Giryes


# ---- recorded from the live services (fixtures/versions_live.json, 2026-12-11) ----

def lookup(arxiv_id: str, verify=None, log: list | None = None):
    async def go():
        async with replay("versions_live.json", log=log) as c:
            r = Resolver(c, verify=verify, verify_name="Test decisions, model-x")
            return await r.resolve(arxiv_id=arxiv_id), r
    return run(go())


def considered(r):
    return {c["key"]: c for c in r.considered}


def test_without_a_verifier_the_lookup_is_as_before_and_asks_nothing_more():
    log: list = []
    res, r = lookup("1406.2661", log=log)
    assert res.record["dblp_key"] == "journals/cacm/GoodfellowPMXWO20"  # unchanged: the decision layer's job
    assert not any("numberOfCreators" in u for u in log)  # no author-list request
    c = considered(r)
    assert c["journals/cacm/GoodfellowPMXWO20"]["why"] == "taken"
    assert c["journals/corr/GoodfellowPMXWOCB14"]["why"] == "preprint"
    assert c["journals/corr/abs-2203-00667"]["authors"] == "differs" and c["journals/corr/abs-2203-00667"]["why"] == "authors"
    assert r.settled  # nothing else the title search saw could be it
    assert res.match["found_by"] == "title" and res.match["score"] == 1.0 and res.match["authors"] == "agrees"
    assert res.match["settled"] is True and "journals/cacm/GoodfellowPMXWO20" not in \
        {c["key"] for c in res.match["considered"]}


def test_with_a_verifier_records_by_the_same_authors_are_considered_too():
    asked = []

    async def verify(ours, hit):
        asked.append(hit["key"])
        return 0.0
    res, r = lookup("1406.2661", verify=verify)
    c = considered(r)
    nips = c["conf/nips/GoodfellowPMXWOCB14"]  # "Generative Adversarial Nets": no title search finds it
    assert nips["found_by"] == "authors" and nips["score"] == 0.926 and nips["authors"] == "agrees"
    assert nips["why"] == "grey_zone" and not nips["preprint"] and nips["venue"] == "NIPS" and nips["year"] == "2014"
    assert not r.settled  # two published records could be the published version
    assert res.match["settled"] is False
    assert asked == []  # choosing between them is the decision layer's (feat/decision-api)
    # other people's papers come last
    assert [x["why"] for x in r.considered][-2:] == ["authors", "authors"]


def test_a_published_version_whose_title_changed_is_listed_never_taken():
    res, r = lookup("1701.07875", verify=lambda o, h: 1.0)
    assert res.record["dblp_key"] == "journals/corr/ArjovskyCB17" and res.is_preprint
    icml = considered(r)["conf/icml/ArjovskyCB17"]  # "Wasserstein Generative Adversarial Networks"
    assert icml["found_by"] == "authors" and icml["score"] < 0.75 and icml["why"] == "title"
    assert "p" not in icml  # below 0.75: never shown to a verifier


def test_iclr_papers_filed_under_corr_keys_are_published_records():
    for arxiv_id, key, venue in (("1312.6114", "journals/corr/KingmaW13", "ICLR 2014"),
                                 ("1511.06434", "journals/corr/RadfordMC15", "ICLR 2016")):
        res, r = lookup(arxiv_id)
        assert res.status == "dblp" and res.record["dblp_key"] == key and not res.is_preprint
        assert res.record["type"] == "inproceedings" and venue in res.record["booktitle"]
        assert r.settled and res.match["found_by"] == "title"


def test_the_preprint_record_is_found_by_the_arxiv_doi_when_its_title_differs():
    """arXiv's current title isn't the one dblp has: the CoRR record is found by its arXiv DOI, and records by the
    same authors from there."""
    fake = FakeDblp({
        "journals/corr/abs-1234-56789": {"title": "An Older Title", "type": "Article", "year": "2020", "venue": "CoRR",
                                         "authors": ["Ann Lee", "Bo Kim"], "doi": "10.48550/ARXIV.1234.56789"},
        "conf/cvpr/LeeK21": {"title": "Something Else", "year": "2021", "venue": "CVPR", "authors": ["Ann Lee", "Bo Kim"]},
    })
    feed = GAN_FEED.replace("1406.2661", "1234.56789").replace("Generative Adversarial Networks", "A Newer Title") \
        .replace("2014-06-10", "2020-06-10")
    feed = feed.split("<author>")[0] + "<author><name>Ann Lee</name></author><author><name>Bo Kim</name></author></entry></feed>"

    async def go():
        async with client(fake, routes={"export.arxiv.org": feed}) as c:
            r = Resolver(c, verify=lambda o, h: 0.0)
            return await r.resolve(arxiv_id="1234.56789"), r
    res, r = run(go())
    assert res.status == "arxiv" and res.match["found_by"] == "arxiv_id"
    cvpr = considered(r)["conf/cvpr/LeeK21"]
    # below 0.75 it can never be a match, so its author list isn't even asked for
    assert cvpr["found_by"] == "authors" and cvpr["authors"] == "unchecked" and cvpr["why"] == "title"
    assert any("numberOfCreators" in q and "abs-1234-56789" in q for q in fake.queries)


CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True, "jev": {"enabled": False}}


def test_how_it_was_matched_is_kept_in_bib_json_and_goes_with_a_paste(tmp_path):
    from snowlit import service
    from snowlit.bib import bib_store
    from snowlit.storage import Library
    L = Library(tmp_path)
    p = L.create_paper({"title": "GAN", "arxiv_id": "1406.2661"}, None)
    res, _ = lookup("1406.2661", verify=lambda o, h: 0.0)
    service.apply_resolved(L, CFG, p, res)
    L.save_meta(p)
    m = bib_store.read_core(L, p["id"])["match"]
    assert L.get(p["id"])["bib"]["match"] == m  # read back with the paper, and never kept in meta.json
    assert "match" not in (json.loads((L.pdir(p["id"]) / "meta.json").read_text(encoding="utf-8")).get("bib") or {})
    assert m["found_by"] == "title" and m["score"] == 1.0 and m["settled"] is False
    nips = next(c for c in m["considered"] if c["key"] == "conf/nips/GoodfellowPMXWOCB14")
    assert nips["why"] == "grey_zone" and nips["found_by"] == "authors"
    # the user's own choice says so, with nothing from the lookup
    fake = FakeDblp({"conf/nips/GoodfellowPMXWOCB14": {"title": "Generative Adversarial Nets", "year": "2014",
                                                        "venue": "NIPS", "authors": GAN_AUTHORS}})

    async def choose():
        async with client(fake) as c:
            return await service.apply_dblp_key(L, CFG, p["id"], "conf/nips/GoodfellowPMXWOCB14", client=c)
    run(choose())
    assert set(bib_store.read_core(L, p["id"])["match"]) == {"found_by", "at"}
    assert bib_store.read_core(L, p["id"])["match"]["found_by"] == "user"
    # a pasted entry was matched by nobody
    meta = L.get(p["id"])
    bib_store.apply_paste(L, CFG, meta, bib_store.UserPaste("@misc{x, title={GAN}, author={A B}, year={2014}}"))
    assert "match" not in bib_store.read_core(L, p["id"])


def test_a_published_entry_is_never_replaced_by_the_preprint(tmp_path):
    from snowlit import service
    from snowlit.bib import bib_store
    from snowlit.storage import Library
    L = Library(tmp_path)
    p = L.create_paper({"title": "Generative Adversarial Networks", "arxiv_id": "1406.2661",
                        "authors": GAN_AUTHORS}, None)
    nips = FakeDblp({"conf/nips/GoodfellowPMXWOCB14": {"title": "Generative Adversarial Nets", "year": "2014",
                                                        "venue": "NIPS", "authors": GAN_AUTHORS}})

    async def choose():
        async with client(nips) as c:
            return await service.apply_dblp_key(L, CFG, p["id"], "conf/nips/GoodfellowPMXWOCB14", client=c)
    run(choose())
    before = bib_store.read_core(L, p["id"])
    # dblp now knows only the preprint: every source answered, so this is not an outage
    corr = FakeDblp({"journals/corr/GoodfellowPMXWOCB14": {"title": "Generative Adversarial Networks", "type": "Article",
                                                           "year": "2014", "venue": "CoRR", "authors": GAN_AUTHORS}})

    async def again(fresh=False):
        async with client(corr, routes={"export.arxiv.org": GAN_FEED}) as c:
            return await service.resolve_bib(L, CFG, p["id"], client=c, fresh=fresh)
    run(again())  # the user's choice is kept as it is (pinned)
    assert bib_store.read_core(L, p["id"])["raw"] == before["raw"]
    m = run(again(fresh=True))  # from scratch: still never a preprint over a published entry
    after = bib_store.read_core(L, p["id"])
    assert after["record"]["dblp_key"] == "conf/nips/GoodfellowPMXWOCB14" and not after["is_preprint"]
    assert after["raw"] == before["raw"] and after["key"] == before["key"]
    assert m["bib"]["lookup_error"]["k"] == "bib.keptPublished"


def test_a_verifier_is_never_asked_about_a_record_by_other_authors():
    """A title that is a little off (as in a reference list) puts our paper and a 2024 paper by other people in the
    grey zone (seen live for "Mask R-CNN for Instance Segmentation"; titles here are made up).
    A differing author list is a failed code check, so only the record by our authors goes to the verifier,
    with its author list."""
    fake = FakeDblp({
        "conf/iccv/HeGDG17": {"title": "Mask R-CNN for Instance Segmentation in Real Time", "year": "2017", "venue": "ICCV",
                              "authors": ["Kaiming He", "Georgia Gkioxari", "Piotr Dollár", "Ross B. Girshick"]},
        "conf/icdsp2/ZhangLLZCYZ24": {"title": "Mask R-CNN for Instance Segmentation of Defects", "year": "2024",
                                      "venue": "ICDSP", "authors": ["Wei Zhang", "Lin Li"]},
    })
    asked = []

    async def verify(ours, hit):
        asked.append((hit["key"], hit.get("authors")))
        return 0.97

    async def go():
        async with client(fake) as c:
            r = Resolver(c, verify=verify, verify_name="Test decisions, model-x")
            return await r.resolve(title="Mask R-CNN for Instance Segmentation",
                                   authors=["Kaiming He", "Georgia Gkioxari"]), r
    res, r = run(go())
    assert [k for k, _ in asked] == ["conf/iccv/HeGDG17"] and "Kaiming He" in asked[0][1]
    assert res.record["dblp_key"] == "conf/iccv/HeGDG17"
    assert res.match["verifier"] == {"by": "Test decisions, model-x", "p": 0.97} and res.match["settled"] is False
    other = considered(r)["conf/icdsp2/ZhangLLZCYZ24"]
    assert other["authors"] == "differs" and other["why"] == "authors" and "p" not in other

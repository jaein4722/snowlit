"""Principle 9: arXiv gets at most one request every 3 s, Crossref sequential requests with a small gap, both
for the whole process; checking every preprint asks arXiv once for all of them (fake clock, no real sleeping)."""
import asyncio

import httpx
import pytest

from snowlit import service
from snowlit.bib import bib_store, pacing
from snowlit.bib.resolver import UA, Resolver
from snowlit.storage import Library
from tests.dblp_fake import FakeDblp
from tests.test_published import CFG, LIVE, live_client, preprint


def test_pacer_spaces_requests_without_a_lock(_paced_without_waiting):
    clock = _paced_without_waiting

    async def go():
        await asyncio.gather(*(pacing.ARXIV.wait() for _ in range(3)))  # three call sites at once
    start = clock["t"]
    asyncio.run(go())
    assert [s for n, s in clock["waits"] if n == "arxiv"] == [3.0, 3.0] and clock["t"] == start + 6  # t, t+3, t+6
    clock["t"] += 10  # a quiet while later: no wait
    asyncio.run(pacing.ARXIV.wait())
    assert len(clock["waits"]) == 2


def test_arxiv_calls_from_different_resolvers_share_one_pace(_paced_without_waiting):
    clock = _paced_without_waiting

    async def go():
        async with live_client() as c:
            await Resolver(c).arxiv_meta("2304.02643")
            await Resolver(c).arxiv_meta("1207.7214")
    asyncio.run(go())
    assert [s for n, s in clock["waits"] if n == "arxiv"] == [3.0]


def test_crossref_calls_have_a_gap(_paced_without_waiting):
    clock = _paced_without_waiting

    async def go():
        async with live_client() as c:
            r = Resolver(c)
            await r.crossref_work("10.1016/j.physletb.2012.08.020")
            await r.crossref_work("10.1103/physrevresearch.7.023217")
    asyncio.run(go())
    assert [s for n, s in clock["waits"] if n == "crossref"] == [pacing.CROSSREF.interval]


def test_checking_every_preprint_asks_arxiv_once(tmp_path, _paced_without_waiting):
    L = Library(tmp_path)
    preprint(L, "Segment Anything", "2304.02643", ["Alexander Kirillov"])
    preprint(L, "Observation of a new particle in the search for the Standard Model Higgs boson with the ATLAS "
                "detector at the LHC", "1207.7214", ["G. Aad"])
    preprint(L, "Neural network matrix product operator: A multi-dimensionally integrable machine learning "
                "potential", "2410.23858", ["Kentaro Hino"])
    log = []
    batch = "".join(LIVE["arxiv"][i].split("<entry>", 1)[1].rsplit("</entry>", 1)[0].join(["<entry>", "</entry>"])
                    for i in ("2304.02643", "1207.7214", "2410.23858"))
    feed = ('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom" '
            f'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">{batch}</feed>')
    base = live_client(log=log)

    async def go():
        def handler(req):
            if "export.arxiv.org" in str(req.url):
                log.append(str(req.url))
                return httpx.Response(200, text=feed)
            return base._transport.handle_request(req)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await service.check_all_upgrades(L, CFG, client=c)
    assert asyncio.run(go()) == 3
    arxiv = [u for u in log if "export.arxiv.org" in u]
    ids = httpx.URL(arxiv[0]).params["id_list"].split(",") if len(arxiv) == 1 else []
    assert sorted(ids) == ["1207.7214", "2304.02643", "2410.23858"]
    status = {p["arxiv_id"]: p["bib"]["published"]["status"] for p in L.papers()}
    assert status == {"2304.02643": "not_found", "1207.7214": "confirmed", "2410.23858": "candidate"}
    assert not [s for n, s in _paced_without_waiting["waits"] if n == "arxiv"]  # one request: nothing to wait for


def test_check_all_when_arxiv_is_down_says_so_for_each_paper(tmp_path):
    L = Library(tmp_path)
    preprint(L, "Segment Anything", "2304.02643", ["Alexander Kirillov"])

    async def go():
        async with live_client(down={"arxiv"}) as c:
            return await service.check_all_upgrades(L, CFG, client=c)
    asyncio.run(go())
    pub = L.papers()[0]["bib"]["published"]
    assert pub["status"] == "failed" and any(s["source"] == "arxiv" and s["answer"] == "failed" for s in pub["sources"])


def test_user_agent_names_the_program_not_a_person():
    assert UA.startswith("Snowlit/") and "@" not in UA


def test_dblp_queries_are_paced_and_bounded_per_lookup(_paced_without_waiting):
    """dblp publishes no rate: one query a second for the whole process, and at most DBLP_PER_LOOKUP per lookup.
    GAN with a verifier set (title search, author lists, the same-authors recall, the record) as recorded live."""
    from tests.dblp_fake import replay
    clock = _paced_without_waiting
    log: list = []

    async def go():
        async with replay("versions_live.json", log=log) as c:
            return await Resolver(c, verify=lambda o, h: 0.0).resolve(arxiv_id="1406.2661")
    res = asyncio.run(go())
    assert res.record["dblp_key"] == "journals/cacm/GoodfellowPMXWO20"
    asked = [u for u in log if "sparql.dblp.org" in u]
    waits = [s for n, s in clock["waits"] if n == "dblp"]
    assert len(asked) <= pacing.DBLP_PER_LOOKUP and len(waits) == len(asked) - 1 and set(waits) == {1.0}


def test_a_lookup_stops_asking_dblp_past_its_budget(monkeypatch):
    from snowlit.i18n import shown
    monkeypatch.setattr(pacing, "DBLP_PER_LOOKUP", 2)
    fake = FakeDblp({"journals/corr/X": {"title": "Some Paper Title", "type": "Article", "year": "2020",
                                         "venue": "CoRR", "authors": ["Ann Lee"]}})
    from tests.dblp_fake import client

    async def go():
        async with client(fake) as c:
            r = Resolver(c)
            return await r.resolve(title="Some Paper Title", authors=["Ann Lee"]), r
    res, r = asyncio.run(go())
    assert len(fake.queries) == 2  # the exact title search and the author list; the record is not asked
    assert any("dblp" in shown(n).lower() and "2" in shown(n) for n in r.notes)


def test_a_dblp_query_that_hangs_is_given_up_with_a_note():
    """A record query once took over 30 s live (DCGAN): each query has its own timeout, and a timeout is
    "couldn't ask", so the lookup moves on to the next source with a note."""
    from snowlit.bib import dblp
    from snowlit.i18n import shown
    timeouts = []

    def handler(req: httpx.Request):
        if "sparql.dblp.org" in str(req.url):
            timeouts.append(req.extensions["timeout"]["read"])
            raise httpx.ReadTimeout("slow", request=req)
        if "export.arxiv.org" in str(req.url):
            return httpx.Response(200, text=LIVE["arxiv"]["2304.02643"])
        return httpx.Response(404)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=30) as c:
            r = Resolver(c)
            return await r.resolve(arxiv_id="2304.02643"), r
    res, r = asyncio.run(go())
    assert timeouts and set(timeouts) == {dblp.TIMEOUT} and dblp.TIMEOUT < 30
    assert res.status == "arxiv" and [n.key for n in r.notes] == ["source.timeout"]  # a timeout, said as one
    assert "ReadTimeout" not in "".join(shown(n) for n in r.notes)


# dblp queries per lookup of the recorded papers (versions_live.json), at one a second: before this change a
# plain lookup sent 6 (title search, author lists, and the record in four queries), with a verifier 7 to 9
QUERIES = {"1406.2661": (3, 5), "1701.07875": (3, 4), "1312.6114": (3, 4), "1511.06434": (3, 4)}


@pytest.mark.parametrize("arxiv_id", list(QUERIES))
def test_a_lookup_sends_few_dblp_queries(arxiv_id):
    """Title search, the author lists of its strong hits, and the record in one query; with a verifier also the
    records by the same authors and the author lists of those whose title could match. Nothing is asked twice."""
    from tests.dblp_fake import replay
    for verify, want in ((None, QUERIES[arxiv_id][0]), (lambda o, h: 0.0, QUERIES[arxiv_id][1])):
        log: list = []

        async def go():
            async with replay("versions_live.json", log=log) as c:
                r = Resolver(c, verify=verify)
                return await r.resolve(arxiv_id=arxiv_id), r
        res, r = asyncio.run(go())
        asked = [u for u in log if "sparql.dblp.org" in u]
        assert not r.notes and res.status == "dblp"
        assert len(asked) == want and len(set(asked)) == len(asked)

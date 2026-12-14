"""A record found by its title, and the published-version check: what code must have checked before anything is
taken or confirmed (cross-review of 0.3.0). Network mocked: dblp by FakeDblp, Crossref and arXiv by routes."""
import asyncio

from snowlit.bib.resolver import Resolver, author_check, title_match_conflict
from tests.dblp_fake import FakeDblp, client

SAM = ["Alexander Kirillov", "Eric Mintun", "Nikhila Ravi", "Hanzi Mao"]


def run(coro):
    return asyncio.run(coro)


def says(p: float):
    """A verifier that answers `p` for every record."""
    async def verify(ours, hit):
        return p
    return verify


def crossref_item(doi: str, title: str, authors: list[str], kind: str = "proceedings-article") -> dict:
    return {"DOI": doi, "title": [title], "type": kind, "issued": {"date-parts": [[2023]]},
            "author": [{"given": a.split()[0], "family": a.split()[-1], "sequence": "first" if i == 0 else "additional"}
                       for i, a in enumerate(authors)], "container-title": ["Some Conference"]}


def crossref_routes(found_doi: str, authors: list[str], own_doi: str = "") -> dict:
    """Crossref: a title search returning `found_doi` (same title), its record by `authors`; `own_doi` unknown."""
    item = crossref_item(found_doi, "Segment Anything", authors)
    routes = {f"api.crossref.org/works/{found_doi}": {"message": item}}
    if own_doi:
        routes[f"api.crossref.org/works/{own_doi}"] = (404, "Resource not found.")
    routes["api.crossref.org/works?"] = {"message": {"items": [item]}}
    return routes


def resolve(routes: dict, **kw):
    async def go():
        async with client(FakeDblp(), routes) as c:
            r = Resolver(c)
            return await r.resolve(title="Segment Anything", **kw), r
    return run(go())


# ---- K2 / C2: a record found by title alone must agree on authors and not contradict our identifiers ----

def test_a_crossref_title_match_by_other_authors_is_not_taken():
    res, r = resolve(crossref_routes("10.1234/other", ["Nobody Else"]), authors=["Alexander Kirillov"])
    assert res is None
    assert any("Nobody Else" in str(n) for n in r.notes)


def test_a_crossref_title_match_with_another_doi_than_ours_is_not_taken():
    # our own DOI's record can't be had (404 at Crossref, unknown to dblp): the title search must not stand in
    # for it with a different DOI, even with the same authors
    res, r = resolve(crossref_routes("10.1234/other", SAM, own_doi="10.1234/own"), authors=SAM, doi="10.1234/own")
    assert res is None


def test_a_crossref_title_match_by_the_same_authors_is_taken():
    res, _ = resolve(crossref_routes("10.1234/sam", SAM), authors=SAM)
    assert res and res.record["doi"] == "10.1234/sam" and res.match["found_by"] == "crossref_title"


def test_one_check_for_every_source_that_finds_by_title():
    rec = {"title": "Segment Anything", "authors": SAM, "doi": "10.1234/sam"}
    assert title_match_conflict(rec, authors=SAM) == ""
    assert title_match_conflict(rec, authors=", ".join(SAM)) == ""  # the "A, B" string form too
    assert title_match_conflict(rec, authors=["Nobody Else"]) == "authors"
    assert title_match_conflict({**rec, "authors": []}, authors=SAM) == "authors"  # can't be shown to agree
    assert title_match_conflict(rec) == ""  # no authors of ours: only the identifiers decide
    assert title_match_conflict(rec, authors=SAM, doi="10.1234/own") == "doi"
    assert title_match_conflict(rec, authors=SAM, doi="10.48550/arXiv.2304.02643") == "doi"
    assert title_match_conflict({**rec, "doi": "10.48550/arXiv.2304.02643"}, doi="10.1234/sam") == ""
    assert title_match_conflict({**rec, "eprint": "2304.02643v2"}, arxiv_id="2304.02643") == ""
    assert title_match_conflict({**rec, "eprint": "2401.00001"}, arxiv_id="2304.02643") == "arxiv_id"
    assert author_check(SAM, []) == "unchecked" and author_check([], SAM) == "unchecked"


# ---- the published-version check ----

def corr(**extra):
    return {"journals/corr/abs-2304-02643": {"title": "Segment Anything", "type": "Article", "year": "2023",
                                             "venue": "CoRR", "authors": SAM, **extra}}


GREY = {"conf/iccv/KirillovMRM23": {"title": "Segment Anything Model", "year": "2023", "venue": "ICCV",
                                     "authors": SAM, "doi": "10.1109/ICCV.2023.1"}}


def check(records: dict, verify=None, *, doi: str = "", routes: dict | None = None):
    async def go():
        async with client(FakeDblp(records), routes or {}) as c:
            r = Resolver(c, verify=verify, verify_name="Test decisions")
            return await r.published_version(title="Segment Anything", authors=SAM, doi=doi), r
    return run(go())


def test_a_renamed_published_version_is_found_next_to_a_strong_corr_match():
    asked = []

    async def verify(ours, hit):
        asked.append(hit["key"])
        return 0.99
    pc, _ = check(corr() | GREY, verify)
    assert asked == ["conf/iccv/KirillovMRM23"]
    assert pc.status == "confirmed" and pc.target["dblp_key"] == "conf/iccv/KirillovMRM23"


def test_a_grey_zone_record_nobody_settled_stays_a_candidate():
    async def down(ours, hit):
        raise RuntimeError("decision API down")
    for verify in (None, says(0.1), down):  # no verifier, the verifier says no, the verifier can't be asked
        pc, _ = check(GREY, verify)
        assert pc.status == "candidate", verify
        assert pc.target["dblp_key"] == "conf/iccv/KirillovMRM23"
        assert not any(e.source == "dblp" and e.answer == "none" for e in pc.evidence)
    pc, _ = check(GREY, down)
    assert any(e.source == "dblp" and e.answer == "failed" and e.error for e in pc.evidence)


def test_a_failed_author_lookup_is_not_reported_as_not_found(monkeypatch):
    from snowlit.bib.dblp import Dblp, SourceUnavailable

    async def fail(self, keys):
        raise SourceUnavailable("dblp timed out")
    monkeypatch.setattr(Dblp, "authors_of", fail)
    pc, _ = check(GREY, says(0.99))
    assert pc.status != "not_found"
    assert any(e.source == "dblp" and e.answer == "failed" for e in pc.evidence)
    assert not any(e.source == "dblp" and e.answer == "none" for e in pc.evidence)


def test_the_verifier_never_overrides_a_doi_that_contradicts_the_paper_s():
    pc, r = check(GREY, says(0.99), doi="10.1234/own")
    assert pc.status != "confirmed"
    assert not any(e.kind == "dblp_verified" for e in pc.evidence)
    assert any(e.kind == "id_mismatch" and e.dblp_key == "conf/iccv/KirillovMRM23" for e in pc.evidence)
    pc, _ = check(GREY, says(0.99), doi="10.1109/ICCV.2023.1")  # its own DOI: confirmed
    assert pc.status == "confirmed"


def test_no_author_list_means_the_first_author_was_not_checked():
    r = Resolver()
    r.ours = {"authors": ""}
    work = crossref_item("10.1234/sam", "Segment Anything", SAM, "journal-article")
    assert r._doi_agrees(work, "Segment Anything", "") == "unchecked"
    r.ours = {"authors": ", ".join(SAM)}
    assert r._doi_agrees(work, "Segment Anything", "") == "agrees"

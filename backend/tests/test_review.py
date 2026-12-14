"""The decision API over a lookup's result (review.py): one confirmed match ("same paper?"), several candidates
("which one?"), and the user's actions. Code checks win; only API, model and probability are kept."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from snowlit import review, service, usage
from snowlit.bib.resolver import Resolved
from snowlit.storage import Library
from tests.dblp_fake import FakeDblp
from tests.test_core import make_pdf

OR_URL = "https://openrouter.ai/api/alpha/decisions"
VIDEO = {"title": "Segment Anything Model for Videos", "type": "Inproceedings", "year": "2023", "venue": "X",
         "authors": ["Alexander Kirillov", "Eric Mintun"], "pages": "1-10", "procTitle": "Proc. X"}
OTHER = {"title": "Segment Anything in Video", "type": "Inproceedings", "year": "2024", "venue": "Y",
         "authors": ["Alexander Kirillov", "Eric Mintun"], "pages": "5-9", "procTitle": "Proc. Y"}
RECORDS = {"conf/x/Y23": VIDEO, "conf/y/Z24": OTHER}
CFG = {"decisions": {"verify": {"api": "openrouter", "model": "", "threshold": 0.9}, "openrouter": {"api_key": "k"}},
       "citekey_pattern": "{auth}{year}{title}", "protect_title": True}
OURS = {"title": "Segment Anything for Video", "authors": "Alexander Kirillov, Eric Mintun", "year": "2023"}


def run(c):
    return asyncio.run(c)


def net(answers=None, records=RECORDS, seen=None):
    """dblp from a FakeDblp, the decision API answering from `answers` (a list, one per call), arXiv 404."""
    fake = FakeDblp(dict(records))
    answers = list(answers or [])

    def handler(req):
        url = str(req.url)
        if url.startswith("https://sparql.dblp.org/"):
            return fake.response(req)
        if url.startswith(OR_URL):
            body = json.loads(req.content)
            if seen is not None:
                seen.append(body)
            return answers.pop(0)(body) if callable(answers[0]) else httpx.Response(200, json=answers.pop(0))
        return httpx.Response(404, text="not found")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def noul(p):
    return {"answers": {"same_work": {"type": "noul", "noul": p}}, "usage": {"input_tokens": 600, "cost": 2.5e-05}}


def pick(choice, probs):
    return {"answers": {"which_record": {"type": "choice", "choice": choice, "probabilities": probs}}}


def paper(tmp_path, key="conf/x/Y23", state=None, arxiv_id=""):
    lib = Library(tmp_path / "lib")
    p = lib.create_paper({"title": "Segment Anything for Video", "authors": ["Alexander Kirillov", "Eric Mintun"],
                          "arxiv_id": arxiv_id}, make_pdf())
    run(service.apply_dblp_key(lib, CFG, p["id"], key, net()))
    if state is not None:
        m = lib.get(p["id"])
        review.store(m, state)
        lib.save_meta(m)
    return lib, p["id"]


def cand(key, rec, authors="agrees", score=0.9, **kw):
    return {"key": key, "title": rec["title"], "venue": rec["venue"], "year": rec["year"], "type": "inproceedings",
            "score": score, "authors": authors, "found_by": "title", **kw}


def bib_files(tmp_path) -> str:
    return "".join(f.read_text(encoding="utf-8") for f in (tmp_path / "lib").rglob("*.json")
                   if f.name in ("bib.json", "identity.json"))


# ---------------- "Check with <model>" on the one confirmed match ----------------
def test_check_confirms_at_or_above_the_threshold_and_keeps_only_api_model_probability(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS, "score": 0.97, "found_by": "title"})
    seen = []
    m = run(review.check(lib, CFG, pid, net([noul(0.96)], seen=seen)))
    rv = m["bib"]["review"]
    assert rv["state"] == "confirmed" and rv["decision"]["answer"] == "yes" and rv["decision"]["p"] == 0.96
    assert rv["decision"]["by"] == "OpenRouter Decisions, ~typesafe/jev-latest"
    # the model compared the paper as it was looked up with the written record, not the record with itself
    assert seen[0]["state"]["our_paper"]["title"] == "Segment Anything for Video"
    assert seen[0]["state"]["candidate_record"]["title"] == "Segment Anything Model for Videos"
    assert lib.get(pid)["bib"]["review"]["state"] == "confirmed"  # one state, read back by any view
    assert "0.96" not in bib_files(tmp_path) and "review" not in bib_files(tmp_path)
    last = json.loads(usage.path().read_text(encoding="utf-8").splitlines()[-1])
    assert last["feature"] == "verify" and last["cost"] == 2.5e-05


def test_check_below_the_threshold_keeps_the_entry_marked(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS, "candidates": [cand("conf/y/Z24", OTHER)]})
    m = run(review.check(lib, CFG, pid, net([noul(0.4)])))
    assert m["bib"]["record"]["dblp_key"] == "conf/x/Y23"  # kept, never rewritten by the model
    assert m["bib"]["review"]["state"] == "doubted" and m["bib"]["review"]["decision"]["answer"] == "no"


def test_a_check_that_could_not_be_asked_says_so_and_keeps_the_prompt(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    m = run(review.check(lib, CFG, pid, net([{"answers": {"same_work": {"type": "refusal"}}}])))
    rv = m["bib"]["review"]
    assert rv["state"] == "check" and rv["decision"]["answer"] == "failed" and "p" not in rv["decision"]
    assert rv["decision"]["lookup_error"]["k"] == "decisions.notAnswered"  # a message, shown in the reader's language


def test_keep_records_the_users_choice(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    m = review.keep(lib, pid)
    assert m["bib"]["review"]["state"] == "kept" and m["bib"]["review"]["kept_at"]


def test_actions_need_a_review_and_a_verifier(tmp_path):
    lib, pid = paper(tmp_path)
    with pytest.raises(ValueError):
        review.keep(lib, pid)
    lib2, pid2 = paper(tmp_path / "b", state={"state": "check", "ours": OURS})
    with pytest.raises(ValueError):
        run(review.check(lib2, {}, pid2, net()))


# ---------------- the list: Use, Let <model> decide, Revert ----------------
def test_use_takes_a_listed_record_and_only_a_listed_one(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "choose", "ours": OURS, "candidates": [cand("conf/y/Z24", OTHER)]})
    with pytest.raises(ValueError):
        run(review.use(lib, CFG, pid, "conf/zz/Nope", net()))
    m = run(review.use(lib, CFG, pid, "conf/y/Z24", net()))
    assert m["bib"]["record"]["dblp_key"] == "conf/y/Z24" and m["bib"]["review"]["state"] == "picked"
    assert m["bib"]["key"].startswith("kirillov")  # the pinned key stays


def _choose_state(*cands):
    return {"state": "choose", "ours": OURS, "candidates": list(cands)}


def test_the_models_pick_is_taken_when_it_clears_the_threshold(tmp_path):
    lib, pid = paper(tmp_path, state=_choose_state(cand("conf/x/Y23", VIDEO, why="taken"), cand("conf/y/Z24", OTHER)))
    seen = []
    m = run(review.let_model_decide(lib, CFG, pid, net([pick("c2", {"c1": 0.03, "c2": 0.95, "none": 0.02})],
                                                      seen=seen)))
    assert set(seen[0]["questions"]["which_record"]["criteria"]) == {"c1", "c2", "none"}
    assert m["bib"]["record"]["dblp_key"] == "conf/y/Z24"
    rv = m["bib"]["review"]
    assert rv["state"] == "confirmed" and rv["decision"] == rv["decision"] | {"answer": "pick", "p": 0.95, "key": "conf/y/Z24"}
    assert [c.get("p") for c in rv["candidates"]] == [0.03, 0.95]
    # the model saw each candidate's authors, fetched by code (as in the automatic path)
    assert "Kirillov" in json.dumps(seen[0]["state"]["candidate_records"]["c2"])
    # the pick is kept as evidence only: API, model and probability in bib.json `match`, nowhere else
    match = json.loads((tmp_path / "lib" / "papers" / pid / "bib.json").read_text(encoding="utf-8"))["match"]
    assert match["verifier"] == {"by": rv["decision"]["by"], "p": 0.95}
    assert match["found_by"] == "user" and match["code_found_by"] == "title"  # asked for by the user: their choice
    assert bib_files(tmp_path).count("0.95") == 1


@pytest.mark.parametrize("answer", [
    pick("c2", {"c1": 0.2, "c2": 0.7, "none": 0.1}),          # below the threshold
    pick("none", {"c1": 0.05, "c2": 0.05, "none": 0.9}),      # none of these
    {"answers": {"which_record": {"type": "choice", "choice": "c2"}}},  # a pick without a probability
    {"answers": {"which_record": {"type": "refusal"}}},       # couldn't ask (not answered)
])
def test_otherwise_the_list_stays_for_the_user(tmp_path, answer):
    lib, pid = paper(tmp_path, state=_choose_state(cand("conf/x/Y23", VIDEO, why="taken"), cand("conf/y/Z24", OTHER)))
    m = run(review.let_model_decide(lib, CFG, pid, net([answer])))
    assert m["bib"]["record"]["dblp_key"] == "conf/x/Y23" and m["bib"]["review"]["state"] == "choose"
    assert m["bib"]["review"]["decision"]["answer"] in ("pick", "none", "failed")


def test_only_records_whose_authors_agree_are_offered_to_the_model(tmp_path):
    lib, pid = paper(tmp_path, state=_choose_state(cand("conf/x/Y23", VIDEO, authors="unchecked"),
                                                   cand("conf/y/Z24", OTHER)))
    seen = []
    run(review.let_model_decide(lib, CFG, pid, net([pick("c1", {"c1": 0.99})], seen=seen)))
    assert list(seen[0]["state"]["candidate_records"]) == ["c1"]
    assert seen[0]["state"]["candidate_records"]["c1"]["title"] == OTHER["title"]
    lib2, pid2 = paper(tmp_path / "b", state=_choose_state(cand("conf/y/Z24", OTHER, authors="differs")))
    with pytest.raises(ValueError):
        run(review.let_model_decide(lib2, CFG, pid2, net()))


def test_an_identifier_mismatch_wins_over_the_models_pick(tmp_path):
    ours = {**OURS, "doi": "10.1/ours"}
    lib, pid = paper(tmp_path, state={"state": "choose", "ours": ours,
                                      "candidates": [cand("conf/y/Z24", OTHER)]})
    m = run(review.let_model_decide(lib, CFG, pid, net([pick("c1", {"c1": 0.99})],
                                                       records={**RECORDS, "conf/y/Z24": {**OTHER, "doi": "10.1/other"}})))
    assert m["bib"]["record"]["dblp_key"] == "conf/x/Y23"
    assert m["bib"]["review"]["state"] == "choose" and m["bib"]["review"]["decision"]["blocked"] == "id_mismatch"


def test_revert_goes_back_to_the_previous_entry(tmp_path):
    lib, pid = paper(tmp_path)
    run(service.apply_dblp_key(lib, CFG, pid, "conf/y/Z24", net()))
    m = lib.get(pid)
    review.store(m, {"state": "doubted", "ours": OURS, "candidates": [cand("conf/y/Z24", OTHER)]})
    lib.save_meta(m)
    assert review.revert_target(lib.get(pid)) == "history"
    m = run(review.revert(lib, CFG, pid, net()))
    assert m["bib"]["record"]["dblp_key"] == "conf/x/Y23" and m["bib"]["review"]["state"] == "choose"


def test_revert_without_history_or_arxiv_id_is_not_offered(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "doubted", "ours": OURS})
    assert review.revert_target(lib.get(pid)) == ""
    with pytest.raises(ValueError):
        run(review.revert(lib, CFG, pid, net()))


# ---------------- right after a lookup (decide) ----------------
def fake_lookup(found_by="title", considered=(), key="conf/x/Y23", rec=VIDEO, verifier=None, arxiv_ok=True):
    """A finished lookup as review.decide reads it: the resolver's list and the written record's match facts."""
    res = Resolved({"dblp_key": key, "title": rec["title"], "authors": rec["authors"], "year": rec["year"],
                    "type": "inproceedings", "booktitle": rec["venue"], "venue_short": rec["venue"]},
                   "dblp", f"https://dblp.org/rec/{key}")
    res.match = {"found_by": found_by, "score": 0.97, "authors": "agrees", "settled": not considered,
                 "verifier": verifier}

    async def arxiv_record(aid):
        if not arxiv_ok:
            raise ValueError("no")
        return {"type": "misc", "title": "Segment Anything for Video", "authors": ["Alexander Kirillov"],
                "year": "2023", "eprint": aid, "url": f"https://arxiv.org/abs/{aid}", "source": "arxiv"}
    r = SimpleNamespace(ours={**OURS, "arxiv_id": "2401.00001"}, considered=list(considered), _authors={},
                        arxiv_record=arxiv_record)
    return r, res


def test_with_verification_off_nothing_is_asked():
    r, res = fake_lookup()
    seen = []
    assert run(review.decide({}, r, res, net(seen=seen))) == (res, None)
    assert seen == []


def test_a_match_by_the_papers_own_identifier_is_never_asked():
    seen = []
    cfg = {**CFG, "decisions": {**CFG["decisions"], "verify": {**CFG["decisions"]["verify"], "check_every": True,
                                                               "choose_auto": True}}}
    for found_by in ("doi", "arxiv_id"):
        r, res = fake_lookup(found_by)
        got, state = run(review.decide(cfg, r, res, net(seen=seen)))
        assert got is res and state["state"] == "settled_by_id" and state["found_by"] == found_by
    assert seen == []


def test_one_match_by_title_waits_for_the_user_unless_check_every_is_on():
    r, res = fake_lookup()
    got, state = run(review.decide(CFG, r, res, net()))
    assert got is res and state["state"] == "check" and state["ours"]["title"] == "Segment Anything for Video"
    assert state["score"] == 0.97 and state["about"]["key"] == "conf/x/Y23" and "decision" not in state


def _every(**kw):
    return {**CFG, "decisions": {**CFG["decisions"], "verify": {**CFG["decisions"]["verify"], **kw}}}


def test_check_every_takes_the_match_at_or_above_the_threshold():
    r, res = fake_lookup()
    got, state = run(review.decide(_every(check_every=True), r, res, net([noul(0.93)])))
    assert got is res and state["state"] == "confirmed" and state["decision"]["p"] == 0.93


def test_check_every_below_the_threshold_lists_the_match_and_keeps_the_arxiv_record():
    r, res = fake_lookup()
    got, state = run(review.decide(_every(check_every=True), r, res, net([noul(0.5)])))
    assert got.status == "arxiv" and got.record["eprint"] == "2401.00001"
    assert state["state"] == "choose" and state["candidates"][0]["key"] == "conf/x/Y23"
    assert state["candidates"][0]["p"] == 0.5 and state["decision"]["answer"] == "no"


def test_check_every_that_could_not_ask_writes_the_match_and_says_so():
    r, res = fake_lookup()
    got, state = run(review.decide(_every(check_every=True), r, res,
                                   net([lambda body: httpx.Response(503, text="down")])))
    assert got is res and state["state"] == "check" and state["decision"]["answer"] == "failed"


def test_a_grey_zone_match_the_resolver_already_asked_about_is_confirmed():
    r, res = fake_lookup(verifier={"by": "OpenRouter Decisions, x", "p": 0.95})
    seen = []
    got, state = run(review.decide(_every(check_every=True), r, res, net(seen=seen)))
    assert got is res and state["state"] == "confirmed" and state["decision"]["p"] == 0.95 and seen == []


CONSIDERED = [
    {"key": "conf/x/Y23", "title": VIDEO["title"], "venue": "X", "year": "2023", "type": "inproceedings",
     "preprint": False, "found_by": "title", "score": 0.97, "authors": "agrees", "why": "taken"},
    {"key": "conf/y/Z24", "title": OTHER["title"], "venue": "Y", "year": "2024", "type": "inproceedings",
     "preprint": False, "found_by": "title", "score": 0.95, "authors": "agrees", "why": "alternate"},
    {"key": "conf/z/Q22", "title": "Segment Anything for Video", "venue": "Z", "year": "2022",
     "type": "inproceedings", "preprint": False, "found_by": "title", "score": 1.0, "authors": "differs",
     "why": "authors"},
]


def test_several_candidates_are_listed_for_the_user():
    r, res = fake_lookup(considered=CONSIDERED)
    seen = []
    got, state = run(review.decide(CFG, r, res, net(seen=seen)))
    assert got is res and state["state"] == "choose" and seen == []
    assert [c["key"] for c in state["candidates"]] == ["conf/x/Y23", "conf/y/Z24"]  # other authors: never listed


def test_choose_auto_lets_the_model_pick_and_code_fetches_the_record():
    r, res = fake_lookup(considered=CONSIDERED)
    from snowlit.bib.resolver import Resolver
    c = net([pick("c2", {"c1": 0.04, "c2": 0.94, "none": 0.02})])
    real = Resolver(c)
    real.ours, real.considered, real._authors = r.ours, r.considered, {}
    got, state = run(review.decide(_every(choose_auto=True), real, res, c))
    assert got.record["dblp_key"] == "conf/y/Z24" and state["state"] == "confirmed"
    assert state["decision"]["key"] == "conf/y/Z24" and state["about"]["key"] == "conf/y/Z24"


def test_the_api_serves_one_state_to_the_panel_and_the_library_list(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from snowlit import server
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS, "score": 0.97, "found_by": "title",
                                      "decision": {"by": "x", "answer": "failed", "at": 1,
                                                   "lookup_error": {"k": "decisions.noKey", "v": {"api": "OpenAI Decisions"}}}})
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    row = next(p for p in tc.get("/api/papers").json() if p["id"] == pid)
    assert row["review"] == {"state": "check", "found_by": "title", "score": 0.97, "candidates": 0}
    full = tc.get(f"/api/papers/{pid}").json()
    assert "OpenAI Decisions" in full["bib"]["review"]["decision"]["lookup_error"]  # text, not a stored key
    assert tc.post(f"/api/papers/{pid}/bib/review/keep").json()["bib"]["review"]["state"] == "kept"
    row = next(p for p in tc.get("/api/papers").json() if p["id"] == pid)
    assert row["review"]["state"] == "kept"  # acting in the panel updates the list, and the other way round
    r = tc.post(f"/api/papers/{pid}/bib/review/check")  # no Decision API in this config: said, not attempted
    assert r.status_code >= 400
    server._state.clear()


# ---------------- through a real lookup (dblp recorded live, fixtures/versions_live.json) ----------------
from tests.dblp_fake import replay  # noqa: E402
from tests.test_versions import GAN_AUTHORS, GAN_FEED  # noqa: E402

LIVE = {**CFG, "jev": {"enabled": False}}


def arxiv_feed(req):
    """arXiv answers for the GAN preprint only (the one feed recorded); any other id is not found."""
    return httpx.Response(200, text=GAN_FEED) if "1406.2661" in str(req.url) else httpx.Response(
        200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>')


def live_resolve(tmp_path, cfg, answers=(), arxiv_id="1406.2661", title="Generative Adversarial Networks",
                 authors=GAN_AUTHORS):
    seen = []
    answers = list(answers)

    def decide(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json=answers.pop(0))
    lib = Library(tmp_path / "lib")
    p = lib.create_paper({"title": title, "arxiv_id": arxiv_id, "authors": list(authors), "year": ""}, None)

    async def go():
        async with replay("versions_live.json", overrides={OR_URL: decide, "export.arxiv.org": arxiv_feed}) as c:
            return await service.resolve_bib(lib, cfg, p["id"], client=c)
    return lib, run(go()), seen


def test_gan_several_candidates_are_listed_and_nothing_is_asked_by_default(tmp_path):
    """The GAN case: CACM 2020 at 1.0 by title, NIPS 2014 "Nets" at 0.926 by author list. Code can't settle."""
    lib, m, seen = live_resolve(tmp_path, LIVE)
    assert m["bib"]["record"]["dblp_key"] == "journals/cacm/GoodfellowPMXWO20"  # written as code found it
    rv = m["bib"]["review"]
    assert rv["state"] == "choose" and seen == []
    keys = [c["key"] for c in rv["candidates"]]
    assert keys[:2] == ["journals/cacm/GoodfellowPMXWO20", "conf/nips/GoodfellowPMXWOCB14"]
    nips = rv["candidates"][1]
    assert nips["found_by"] == "authors" and nips["score"] == 0.926 and nips["authors"] == "agrees"
    assert all(c["authors"] != "differs" and not c.get("preprint") for c in rv["candidates"])
    assert rv["ours"]["title"] == "Generative Adversarial Networks"


def test_gan_with_automatic_choice_asks_once_and_takes_a_confident_pick(tmp_path):
    cfg = {**LIVE, "decisions": {**LIVE["decisions"], "verify": {**LIVE["decisions"]["verify"], "choose_auto": True}}}
    lib, m, seen = live_resolve(tmp_path, cfg, [pick("c1", {"c1": 0.96, "c2": 0.03, "none": 0.01})])
    assert len(seen) == 1 and set(seen[0]["questions"]) == {"which_record"}
    offered_titles = [c["title"] for c in seen[0]["state"]["candidate_records"].values()]
    assert "Generative Adversarial Nets" in offered_titles
    assert all(c.get("authors") for c in seen[0]["state"]["candidate_records"].values())  # code's author lists
    rv = m["bib"]["review"]
    assert rv["state"] == "confirmed" and rv["decision"]["key"] == "journals/cacm/GoodfellowPMXWO20"
    assert m["bib"]["record"]["dblp_key"] == "journals/cacm/GoodfellowPMXWO20"
    match = m["bib"]["match"]  # how it was found is kept, with the model's answer as evidence
    assert match["found_by"] == "title" and match["considered"] and match["verifier"]["p"] == 0.96


def test_gan_with_an_unsure_pick_keeps_the_list(tmp_path):
    cfg = {**LIVE, "decisions": {**LIVE["decisions"], "verify": {**LIVE["decisions"]["verify"], "choose_auto": True}}}
    lib, m, seen = live_resolve(tmp_path, cfg, [pick("c2", {"c1": 0.3, "c2": 0.6, "none": 0.1})])
    rv = m["bib"]["review"]
    assert rv["state"] == "choose" and rv["decision"]["answer"] == "pick" and rv["decision"]["p"] == 0.6
    assert {c["key"]: c.get("p") for c in rv["candidates"]}["conf/nips/GoodfellowPMXWOCB14"] == 0.6
    assert m["bib"]["record"]["dblp_key"] == "journals/cacm/GoodfellowPMXWO20"


def test_one_settled_match_by_title_offers_the_check(tmp_path):
    lib, m, seen = live_resolve(tmp_path, LIVE, arxiv_id="1312.6114", title="Auto-Encoding Variational Bayes",
                                authors=["Diederik P. Kingma", "Max Welling"])
    rv = m["bib"]["review"]
    assert m["bib"]["record"]["dblp_key"] == "journals/corr/KingmaW13" and seen == []
    assert rv["state"] == "check" and rv["found_by"] == "title" and rv["score"] == 1.0
    every = {**LIVE, "decisions": {**LIVE["decisions"], "verify": {**LIVE["decisions"]["verify"], "check_every": True}}}
    lib, m, seen = live_resolve(tmp_path / "b", every, [noul(0.97)], arxiv_id="1312.6114",
                                title="Auto-Encoding Variational Bayes", authors=["Diederik P. Kingma", "Max Welling"])
    assert m["bib"]["review"]["state"] == "confirmed" and list(seen[0]["questions"]) == ["same_work"]


def test_a_lookup_that_lands_on_the_same_record_keeps_the_earlier_answer(tmp_path):
    """Keep, a pick or the model's answer stand when a later lookup writes the same record: no prompt, no cost."""
    every = {**LIVE, "decisions": {**LIVE["decisions"], "verify": {**LIVE["decisions"]["verify"], "check_every": True}}}
    kw = dict(arxiv_id="1312.6114", title="Auto-Encoding Variational Bayes", authors=["Diederik P. Kingma", "Max Welling"])
    lib, m, seen = live_resolve(tmp_path, LIVE, **kw)
    assert m["bib"]["review"]["state"] == "check"
    review.keep(lib, m["id"])

    async def again():
        async with replay("versions_live.json", overrides={OR_URL: lambda req: seen.append(1) or httpx.Response(500),
                                                            "export.arxiv.org": arxiv_feed}) as c:
            return await service.resolve_bib(lib, every, m["id"], client=c)
    seen = []
    m2 = run(again())
    assert m2["bib"]["review"]["state"] == "kept" and seen == []


def test_the_state_follows_the_entry_that_stayed(tmp_path):
    """The model rates the record the paper already has below the threshold, and nothing better is found: the entry
    stays, so the review says doubted (marked, list and revert), not "not taken"."""
    lib, pid = paper(tmp_path)
    m = lib.get(pid)
    r, res = fake_lookup()
    state = {"state": "choose", "ours": OURS, "candidates": [cand("conf/x/Y23", VIDEO, why="not_taken", p=0.4)],
             "decision": {"by": "x", "answer": "no", "p": 0.4, "key": "conf/x/Y23"}}
    got = review.reconcile(state, None, m, None)
    assert got["state"] == "doubted" and got["about"]["key"] == "conf/x/Y23"
    # a lookup's record that was not written (an existing published entry kept): its "check" gives way to the
    # earlier review of the entry that stayed, or to none
    other = fake_lookup(key="conf/y/Z24", rec=OTHER)[1]
    prior = {"state": "kept", "about": {"key": "conf/x/Y23"}}
    assert review.reconcile({"state": "check", "about": {"key": "conf/y/Z24"}}, prior, m, other) == prior
    assert review.reconcile({"state": "check", "about": {"key": "conf/y/Z24"}}, None, m, other) is None
    assert review.reconcile({"state": "check"}, None, m, res)["state"] == "check"


def test_a_crossref_match_the_model_rejects_is_not_listed_without_a_dblp_key():
    r, res = fake_lookup(found_by="crossref_title", key="")
    res.record["doi"] = "10.1/x"
    got, state = run(review.decide(_every(check_every=True), r, res, net([noul(0.4)])))
    assert state["state"] == "choose" and state["candidates"] == [] and state["decision"]["answer"] == "no"


def test_keep_in_a_list_records_the_entry_in_use(tmp_path):
    lib, pid = paper(tmp_path, state=_choose_state(cand("conf/x/Y23", VIDEO, why="taken"), cand("conf/y/Z24", OTHER)))
    rv = review.keep(lib, pid)["bib"]["review"]
    assert rv["state"] == "kept" and rv["about"]["key"] == "conf/x/Y23"


def test_without_a_decision_api_a_lookup_is_as_before(tmp_path):
    lib, m, seen = live_resolve(tmp_path, {"citekey_pattern": "{auth}{year}{title}", "protect_title": True})
    assert "review" not in m["bib"] and seen == []
    assert m["bib"]["record"]["dblp_key"] == "journals/cacm/GoodfellowPMXWO20"


def test_the_models_pick_is_fetched_within_the_lookups_dblp_budget():
    """The pick's record is fetched by the lookup's own resolver: its cache and its query budget. With the budget
    spent, the pick isn't taken (couldn't ask dblp) and the list stays."""
    from snowlit.bib.dblp import Budget
    from snowlit.bib.resolver import Resolver
    r, res = fake_lookup(considered=CONSIDERED)
    c = net([pick("c2", {"c2": 0.97})])
    real = Resolver(c)
    real.ours, real.considered, real._authors = r.ours, r.considered, {}
    real._budget = Budget(0)
    got, state = run(review.decide(_every(choose_auto=True), real, res, c))
    assert got is res and state["state"] == "choose" and state["decision"]["answer"] == "pick"
    assert state["decision"]["lookup_error"]


# ---------------- a record the user chose is pinned ----------------
def _in_replay(fn, answers=()):
    seen = []

    async def go():
        async with replay("versions_live.json", overrides={OR_URL: lambda req: seen.append(1) or httpx.Response(
                200, json=list(answers)[len(seen) - 1]), "export.arxiv.org": arxiv_feed}) as c:
            return await fn(c)
    return run(go()), seen


@pytest.mark.parametrize("cfg", [LIVE, {"citekey_pattern": "{auth}{year}{title}", "protect_title": True}],
                         ids=["verify-on", "verify-off"])
def test_a_record_the_user_picked_survives_a_new_lookup(tmp_path, cfg):
    """GAN: code takes CACM 2020, the user picks NIPS 2014. Looking up again keeps NIPS (key and history as they
    were) and offers CACM in the list with Use; "from scratch" takes code's record and keeps the key."""
    lib = Library(tmp_path / "lib")
    pid = lib.create_paper({"title": "Generative Adversarial Networks", "arxiv_id": "1406.2661",
                            "authors": list(GAN_AUTHORS), "year": ""}, None)["id"]
    nips, cacm = "conf/nips/GoodfellowPMXWOCB14", "journals/cacm/GoodfellowPMXWO20"
    # what Use writes (service.apply_dblp_key): the record fetched again, found_by "user"
    from snowlit.bib.bib_store import apply_resolved
    m = apply_resolved(lib, cfg, lib.get(pid), Resolved(
        {"dblp_key": nips, "title": "Generative Adversarial Nets", "authors": list(GAN_AUTHORS), "year": "2014",
         "type": "inproceedings", "booktitle": "NIPS", "venue_short": "NIPS"}, "dblp", f"https://dblp.org/rec/{nips}",
        match={"found_by": "user", "at": 1.0}))
    m.update(title="Generative Adversarial Networks", year="")  # searched as recorded (the entry sets NIPS's)
    m = lib.save_meta(m)
    key = m["bib"]["key"]
    hist = len(m["bib"]["history"])
    m, seen = _in_replay(lambda c: service.resolve_bib(lib, cfg, pid, client=c))
    b = m["bib"]
    assert b["record"]["dblp_key"] == nips and b["key"] == key and len(b["history"]) == hist and seen == []
    assert b["match"]["found_by"] == "user"
    rv = b["review"]
    assert rv["state"] == "picked" and rv["newer"] == cacm
    assert {c["key"]: c["why"] for c in rv["candidates"]}.get(cacm) in ("newer", "taken")
    # the newer find is taken only by the user: Use (from the list), or a lookup from scratch
    m, _ = _in_replay(lambda c: service.resolve_bib(lib, cfg, pid, client=c, fresh=True))
    b = m["bib"]
    assert b["record"]["dblp_key"] == cacm and b["key"] == key and len(b["history"]) == hist + 1
    assert b["history"][-1]["record"]["dblp_key"] == nips and b["match"]["found_by"] != "user"


def test_keep_as_is_pins_the_record_and_a_check_upgrade_leaves_it(tmp_path):
    every = {**LIVE, "decisions": {**LIVE["decisions"], "verify": {**LIVE["decisions"]["verify"], "check_every": True}}}
    kw = dict(arxiv_id="1312.6114", title="Auto-Encoding Variational Bayes", authors=["Diederik P. Kingma", "Max Welling"])
    lib, m, _ = live_resolve(tmp_path, LIVE, **kw)
    m = review.keep(lib, m["id"])
    assert m["bib"]["match"]["found_by"] == "user" and m["bib"]["match"]["code_found_by"] == "title"
    raw = m["bib"]["raw"]
    m, seen = _in_replay(lambda c: service.resolve_bib(lib, every, m["id"], client=c))
    assert m["bib"]["raw"] == raw and m["bib"]["review"]["state"] == "kept" and seen == []

    async def upgrade(c):
        try:
            return await service.check_upgrade(lib, every, m["id"], c)
        except Exception:
            return lib.get(m["id"])
    m2, seen = _in_replay(upgrade)
    assert m2["bib"]["raw"] == raw and m2["bib"]["match"]["found_by"] == "user" and seen == []


@pytest.mark.parametrize("old", [False, True], ids=["0.3", "0.2-identity"])
@pytest.mark.parametrize("cfg", [LIVE, {"citekey_pattern": "{auth}{year}{title}", "protect_title": True}],
                         ids=["verify-on", "verify-off"])
def test_from_scratch_starts_from_the_paper_not_from_a_matched_records_doi(tmp_path, cfg, old):
    """GAN: the first lookup writes CACM 2020 (its DOI is the record's, not the paper's: service.paper_doi), the
    user picks NIPS 2014, then "Look up again from scratch". With verify on, the lookup is by title again, so the
    list (CACM 2020 and NIPS 2014) comes back, not CACM "settled by the paper's own DOI"; with it off, code's
    choice is taken as before."""
    lib, m, _ = live_resolve(tmp_path, cfg)
    pid, key = m["id"], m["bib"]["key"]
    nips, cacm = "conf/nips/GoodfellowPMXWOCB14", "journals/cacm/GoodfellowPMXWO20"
    assert m["bib"]["record"]["dblp_key"] == cacm and service.paper_doi(lib, lib.get(pid)) == ""
    from snowlit.bib.bib_store import apply_resolved
    m = apply_resolved(lib, cfg, lib.get(pid), Resolved(
        {"dblp_key": nips, "title": "Generative Adversarial Nets", "authors": list(GAN_AUTHORS), "year": "2014",
         "type": "inproceedings", "booktitle": "NIPS", "venue_short": "NIPS"}, "dblp", f"https://dblp.org/rec/{nips}",
        match={"found_by": "user", "at": 1.0}))
    m.update(title="Generative Adversarial Networks", year="")  # the paper's own title, as recorded
    lib.save_meta(m)
    if old:  # 0.2 copied the taken record's DOI into identity.json, with no word on where it came from
        from tests.test_identity import legacy
        legacy(lib, {"id": pid}, "10.1145/3422622")
        assert lib.get(pid)["doi"] == "10.1145/3422622" and service.paper_doi(lib, lib.get(pid)) == ""
    m, seen = _in_replay(lambda c: service.resolve_bib(lib, cfg, pid, client=c, fresh=True))
    b = m["bib"]
    assert b["key"] == key and b["record"]["dblp_key"] == cacm and b["match"]["found_by"] != "doi"
    if cfg is LIVE:
        rv = b["review"]
        assert rv["state"] == "choose" and seen == []
        assert [c["key"] for c in rv["candidates"]][:2] == [cacm, nips]
    else:
        assert "review" not in b


# ---------------- couldn't ask is not "settled" ----------------
@pytest.mark.parametrize("found_by", ["arxiv_id", "doi"])
def test_a_fallback_after_a_failed_source_is_not_settled_by_the_papers_id(found_by):
    r, res = fake_lookup(found_by)
    r.notes = ["DBLP: ReadTimeout"]
    got, state = run(review.decide(_every(check_every=True), r, res, net()))
    assert got is res and state["state"] == "unavailable" and state["lookup_error"]
    r.notes = []
    assert run(review.decide(CFG, r, res, net()))[1]["state"] == "settled_by_id"


def test_nothing_found_because_a_source_failed_says_so():
    r, _ = fake_lookup()
    r.notes = ["DBLP: ReadTimeout"]
    got, state = run(review.decide(CFG, r, None, net()))
    assert got is None and state["state"] == "unavailable"


def test_dblp_timing_out_live_shows_couldnt_ask_with_the_reason(tmp_path):
    """The live case: dblp's SPARQL service gives no answer, the lookup falls back to the arXiv record. The review
    says it couldn't ask (with the reason, in the reader's language), not that the paper's own id settled it."""
    seen = []

    def handler(req):
        url = str(req.url)
        if "dblp.org" in url:
            raise httpx.ReadTimeout("timed out", request=req)
        if url.startswith(OR_URL):
            seen.append(1)
            return httpx.Response(500)
        if "export.arxiv.org" in url:
            return httpx.Response(200, text=GAN_FEED)
        return httpx.Response(404, json={})
    lib = Library(tmp_path / "lib")
    p = lib.create_paper({"title": "Generative Adversarial Networks", "arxiv_id": "1406.2661",
                          "authors": list(GAN_AUTHORS), "year": ""}, None)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await service.resolve_bib(lib, _every(check_every=True), p["id"], client=c)
    m = run(go())
    rv = m["bib"]["review"]
    assert m["bib"]["status"] == "arxiv" and rv["state"] == "unavailable" and seen == []
    from snowlit import i18n
    assert rv["failed"] == ["DBLP"]  # the panel names the source that failed and where the entry came from
    i18n.set_language("en")
    assert "DBLP did not answer in time" in json.dumps(i18n.present(rv)["lookup_error"])
    from snowlit import server  # the library row gets the reason too (its badge's tooltip)
    assert "DBLP did not answer in time" in json.dumps(i18n.present(server._review_summary(rv))["lookup_error"])


def test_the_failed_sources_are_named_and_other_errors_keep_their_name():
    from snowlit import i18n
    from snowlit.bib.dblp import unreachable
    req = httpx.Request("GET", "https://example.org/")
    notes = [unreachable("DBLP", httpx.ReadTimeout("t", request=req)).args[0],
             unreachable("Crossref", httpx.ConnectError("refused", request=req)).args[0],
             i18n.t("source.unparsable", source="DBLP"), i18n.t("dblp.tooMany", n=8), "a plain note",
             i18n.t("bib.keptPublished")]
    assert review.failed_sources(notes) == ["DBLP", "Crossref"]
    i18n.set_language("en")
    assert str(unreachable("Crossref", httpx.ConnectError("refused", request=req))) == "Couldn't reach Crossref: ConnectError"
    assert str(unreachable("arXiv", httpx.ConnectTimeout("t", request=req))) == "arXiv did not answer in time"


def test_a_pick_the_user_asked_for_says_the_model_chose_it(tmp_path):
    # the pick is another record: written, found_by user, chosen_by model
    lib, pid = paper(tmp_path, state=_choose_state(cand("conf/x/Y23", VIDEO, why="taken"), cand("conf/y/Z24", OTHER)))
    m = run(review.let_model_decide(lib, CFG, pid, net([pick("c2", {"c1": 0.01, "c2": 0.99})])))
    assert m["bib"]["record"]["dblp_key"] == "conf/y/Z24" and m["bib"]["match"]["chosen_by"] == "model"
    assert m["bib"]["match"]["found_by"] == "user" and m["bib"]["match"]["verifier"]["p"] == 0.99
    # the pick is the record already in use: pinned the same way
    lib, pid = paper(tmp_path / "b", state=_choose_state(cand("conf/x/Y23", VIDEO, why="taken"), cand("conf/y/Z24", OTHER)))
    m = run(review.let_model_decide(lib, CFG, pid, net([pick("c1", {"c1": 0.97, "c2": 0.02})])))
    match = m["bib"]["match"]
    assert match["found_by"] == "user" and match["chosen_by"] == "model" and match["verifier"]["p"] == 0.97
    # Keep as is is the user's own choice, not the model's
    lib, pid = paper(tmp_path / "c", state=_choose_state(cand("conf/x/Y23", VIDEO, why="taken")))
    assert "chosen_by" not in review.keep(lib, pid)["bib"]["match"]


# ---------------- what a failed call leaves in the library, and read-only libraries ----------------
MARKER = "sk-or-SECRET-MARKER-1234"


def _deny(body):
    return httpx.Response(401, text=f'{{"error": "invalid key {MARKER}"}}')


def library_text(tmp_path) -> str:
    return "".join(f.read_text(encoding="utf-8") for f in (tmp_path / "lib").rglob("*.json"))


def test_a_services_error_text_is_never_kept_in_the_library(tmp_path):
    """C10: a decision API's diagnostic may echo request material. The library keeps a message key and safe values
    (API, HTTP status); the full text is only in the response to the action."""
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS, "score": 0.97, "found_by": "title"})
    m = run(review.check(lib, CFG, pid, net([_deny])))
    d = m["bib"]["review"]["decision"]
    assert d["answer"] == "failed" and MARKER in d["detail"]  # the live answer says what the service said
    assert MARKER not in library_text(tmp_path)
    from snowlit import i18n
    kept = lib.get(pid)["bib"]["review"]["decision"]
    assert "401" in i18n.shown(kept["lookup_error"]) and "detail" not in kept
    # the same through a lookup that asks (check every match), and through the resolver's grey-zone verifier
    r, res = fake_lookup()
    _, state = run(review.decide(_every(check_every=True), r, res, net([_deny])))
    meta = lib.get(pid)
    review.store(meta, state)
    lib.save_meta(meta)
    assert MARKER not in library_text(tmp_path)
    from snowlit.ai import decisions
    from snowlit.i18n import t as tr
    e = decisions._http_error("OpenRouter Decisions", httpx.Response(401, text=MARKER))
    assert MARKER in i18n.shown(e) and MARKER not in json.dumps(i18n.stored(tr("jev.verifyFailed", error=e)))


def _read_only(tmp_path, state):
    from snowlit.storage import atomic_write_json
    lib, pid = paper(tmp_path, state=state)
    atomic_write_json(tmp_path / "lib" / "library.json", {"format": 99})
    return Library(tmp_path / "lib"), pid


def test_a_read_only_library_spends_no_decision_call(tmp_path):
    """D4: the answer would be kept with the paper; on a read-only library nothing is asked (no paid call)."""
    seen = []
    lib, pid = _read_only(tmp_path, {"state": "check", "ours": OURS, "score": 0.97, "found_by": "title"})
    with pytest.raises(ValueError):
        run(review.check(lib, CFG, pid, net([noul(0.97)], seen=seen)))
    lib, pid = _read_only(tmp_path / "b", _choose_state(cand("conf/x/Y23", VIDEO), cand("conf/y/Z24", OTHER)))
    with pytest.raises(ValueError):
        run(review.let_model_decide(lib, CFG, pid, net([pick("c1", {"c1": 0.99})], seen=seen)))
    with pytest.raises(ValueError):
        run(service.resolve_bib(lib, _every(check_every=True), pid, client=net([noul(0.97)], seen=seen)))
    assert seen == []


# ---------------- same record: like with like (K1) ----------------
def _outage(req):
    """dblp and Crossref down, arXiv up."""
    url = str(req.url)
    if "dblp.org" in url:
        raise httpx.ReadTimeout("timed out", request=req)
    if "crossref.org" in url:
        return httpx.Response(503, text="down")
    if "export.arxiv.org" in url:
        return arxiv_feed(req)
    return httpx.Response(404, json={})


@pytest.mark.parametrize("cfg", [LIVE, {"citekey_pattern": "{auth}{year}{title}", "protect_title": True}],
                         ids=["verify-on", "verify-off"])
def test_an_outage_never_replaces_a_pinned_published_record_with_the_preprint(tmp_path, cfg):
    """The user picked the published (Crossref) record; dblp and Crossref are down and the lookup ends at the arXiv
    record with the same title. A preprint is never the same record as a published one: the pick stays."""
    from snowlit.bib.bib_store import apply_resolved
    lib = Library(tmp_path / "lib")
    pid = lib.create_paper({"title": "Generative Adversarial Networks", "arxiv_id": "1406.2661",
                            "authors": list(GAN_AUTHORS), "year": ""}, None)["id"]
    cacm = {"title": "Generative Adversarial Networks", "authors": list(GAN_AUTHORS), "year": "2020",
            "type": "article", "journal": "Commun. ACM", "doi": "10.1145/3422622", "volume": "63", "pages": "139-144"}
    m = lib.save_meta(apply_resolved(lib, cfg, lib.get(pid), Resolved(
        cacm, "doi", "https://doi.org/10.1145/3422622", match={"found_by": "user", "at": 1.0})))
    raw, key = m["bib"]["raw"], m["bib"]["key"]

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_outage)) as c:
            return await service.resolve_bib(lib, cfg, pid, client=c)
    b = run(go())["bib"]
    assert b["status"] == "doi" and not b["is_preprint"] and b["raw"] == raw and b["key"] == key
    assert b["match"]["found_by"] == "user"


def test_records_are_the_same_only_by_a_shared_identifier():
    e = review._entry_of_record
    pub = e({"title": "T", "doi": "10.1/x"}, "doi")
    pre = e({"title": "T", "eprint": "1406.2661v1"}, "arxiv")
    assert not review._same(pub, pre) and not review._same(pre, pub)  # published vs preprint, same title
    assert not review._same(e({"title": "T", "doi": "10.1/x"}, "doi"), e({"title": "T"}, "doi"))  # id vs none
    assert review._same(e({"title": "T", "doi": "10.1/X"}, "doi"), e({"title": "other", "doi": "10.1/x"}, "doi"))
    assert review._same(pre, e({"title": "T2", "eprint": "1406.2661v3"}, "arxiv"))  # arXiv versions: one record
    assert review._same(e({"title": "T"}, "doi"), e({"title": "t "}, "doi"))  # no identifiers at all: by title


def test_revert_restores_the_kept_entry_itself_without_a_new_lookup(tmp_path):
    """K6: the previous entry is in bib.history with its record. Revert renders that record again; it does not
    strip the arXiv version and fetch the paper again (which would bring back different metadata)."""
    from snowlit.bib.bib_store import apply_resolved
    lib = Library(tmp_path / "lib")
    pid = lib.create_paper({"title": "Generative Adversarial Networks", "arxiv_id": "1406.2661",
                            "authors": list(GAN_AUTHORS)}, None)["id"]
    v1 = {"type": "misc", "title": "Generative Adversarial Networks", "authors": list(GAN_AUTHORS), "year": "2014",
          "eprint": "1406.2661v1", "url": "https://arxiv.org/abs/1406.2661v1", "source": "arxiv"}
    before = lib.save_meta(apply_resolved(lib, CFG, lib.get(pid), Resolved(dict(v1), "arxiv",
                                                                          "https://arxiv.org/abs/1406.2661v1", True)))
    m = apply_resolved(lib, CFG, lib.get(pid), Resolved(
        {"dblp_key": "conf/y/Z24", "title": OTHER["title"], "authors": OTHER["authors"], "year": "2024",
         "type": "inproceedings", "booktitle": "Y", "venue_short": "Y"}, "dblp", "https://dblp.org/rec/conf/y/Z24"))
    review.store(m, {"state": "doubted", "ours": OURS, "candidates": [cand("conf/y/Z24", OTHER)]})
    lib.save_meta(m)
    asked = []

    def anything(req):  # a fresh lookup would get newer metadata (v3, another year)
        asked.append(str(req.url))
        return httpx.Response(200, text=GAN_FEED.replace("2014", "2016"))
    c = httpx.AsyncClient(transport=httpx.MockTransport(anything))
    m = run(review.revert(lib, CFG, pid, c))
    assert asked == []
    assert m["bib"]["record"] == before["bib"]["record"] and m["bib"]["raw"] == before["bib"]["raw"]
    assert m["bib"]["record"]["eprint"] == "1406.2661v1" and m["bib"]["key"] == before["bib"]["key"]
    assert m["bib"]["history"][-1]["record"]["dblp_key"] == "conf/y/Z24"  # the doubted entry is kept in history
    assert m["bib"]["match"]["found_by"] == "user"  # the user's choice: a later lookup keeps it


def _gan_while_dblp_times_out(tmp_path):
    """The GAN preprint looked up while dblp times out: the arXiv record is written, the review says it couldn't ask."""
    def handler(req):
        if "dblp.org" in str(req.url):
            raise httpx.ReadTimeout("timed out", request=req)
        if "export.arxiv.org" in str(req.url):
            return arxiv_feed(req)
        return httpx.Response(404, json={})
    lib = Library(tmp_path / "lib")
    p = lib.create_paper({"title": "Generative Adversarial Networks", "arxiv_id": "1406.2661",
                          "authors": list(GAN_AUTHORS), "year": ""}, None)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await service.resolve_bib(lib, LIVE, p["id"], client=c)
    m = run(go())
    assert m["bib"]["status"] == "arxiv" and m["bib"]["review"]["state"] == "unavailable"
    return lib, m


def test_keep_settles_a_fallback_and_a_published_version_found_later_is_offered_not_written(tmp_path):
    from snowlit.bib import bib_store
    lib, m = _gan_while_dblp_times_out(tmp_path)
    m = review.keep(lib, m["id"])  # "Keep this citation"
    assert m["bib"]["review"]["state"] == "kept" and bib_store.pinned(m["bib"])
    assert m["bib"]["review"]["state"] not in review.ACTIVE and m["bib"]["review"]["about"]["status"] == "arxiv"
    raw = m["bib"]["raw"]
    # dblp answers again: the NIPS / CACM records are found, offered in the list, never written
    m, seen = _in_replay(lambda c: service.resolve_bib(lib, LIVE, m["id"], client=c))
    rv = m["bib"]["review"]
    assert m["bib"]["raw"] == raw and m["bib"]["status"] == "arxiv" and seen == []
    assert rv["state"] == "kept" and rv["newer"] in {c["key"] for c in rv["candidates"]}
    # the published-version check still runs for the kept preprint and keeps its answer next to it
    m, _ = _in_replay(lambda c: service.check_upgrade(lib, LIVE, m["id"], c))
    assert m["bib"]["raw"] == raw and (m["bib"].get("published") or {}).get("target")

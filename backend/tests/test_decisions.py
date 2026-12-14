"""Decision APIs (ai/decisions.py): adapters, settings, the resolver's verifier hook, the evaluation set."""
import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from snowlit import service
from snowlit.ai import decisions
from snowlit.ai.decisions import DecisionError, NotAnswered, Use
from tests.dblp_fake import FakeDblp

FIX = Path(__file__).parent / "fixtures" / "decisions"
OR_URL = "https://openrouter.ai/api/alpha/decisions"
OA_URL = "https://api.openai.com/v1/decisions"


def run(c):
    return asyncio.run(c)


def mock(responder, log=None):
    def handler(req):
        if log is not None:
            log.append(req)
        return responder(req)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def reply(status=200, **kw):
    return lambda req: httpx.Response(status, **kw)


OR = Use("openrouter", "~typesafe/jev-latest", "or-key")
OA = Use("openai", "gpt-6-luna", "oa-key")
OURS = {"title": "Generative Adversarial Networks", "authors": "Ian J. Goodfellow, Yoshua Bengio", "year": "2014",
        "arxiv_id": "1406.2661", "doi": ""}
CAND = {"key": "conf/nips/GoodfellowPMXWOCB14", "title": "Generative Adversarial Nets", "venue": "NIPS",
        "year": "2014", "type": "inproceedings", "authors": ["Ian J. Goodfellow", "Yoshua Bengio"]}


# ---------------- request shapes ----------------
def test_openrouter_request_shape():
    log = []
    c = mock(reply(json={"answers": {"same_work": {"type": "noul", "noul": 0.91, "confidence": 0.7}}}), log)
    assert run(decisions.same_paper(OR, OURS, CAND, c)) == 0.91
    req = log[0]
    assert str(req.url) == OR_URL and req.headers["authorization"] == "Bearer or-key"
    body = json.loads(req.content)
    assert body["model"] == "~typesafe/jev-latest"
    q = body["questions"]["same_work"]
    assert q["type"] == "noul" and set(q["criteria"]) == {"true", "false"} and q["instructions"]
    # only public metadata, as an object; candidate authors joined
    assert body["state"]["our_paper"]["arxiv_id"] == "1406.2661"
    assert body["state"]["candidate_record"]["authors"] == "Ian J. Goodfellow, Yoshua Bengio"
    assert "doi" not in body["state"]["our_paper"]  # empty fields are left out

    log2 = []
    c2 = mock(reply(json={"answers": {"difficulty": {"type": "choice", "choice": "light",
                                                      "probabilities": {"light": 0.8, "strong": 0.2}}}}), log2)
    assert run(decisions.route(OR, "what is x", "T", c2)) == "light"
    q2 = json.loads(log2[0].content)["questions"]["difficulty"]
    assert q2["type"] == "choice" and set(q2["criteria"]) == {"light", "strong"}


def test_openai_request_shape():
    log = []
    c = mock(reply(json={"model": "gpt-6-luna",
                         "answers": [{"type": "predicate", "name": "same_work", "probability": 0.95}]}), log)
    assert run(decisions.same_paper(OA, OURS, CAND, c)) == 0.95
    req = log[0]
    assert str(req.url) == OA_URL and req.headers["authorization"] == "Bearer oa-key"
    body = json.loads(req.content)
    assert body["model"] == "gpt-6-luna" and isinstance(body["input"], str)
    assert json.loads(body["input"])["candidate_record"]["title"] == "Generative Adversarial Nets"
    assert body["questions"] == [{"type": "predicate", "name": "same_work",
                                  "instructions": body["questions"][0]["instructions"]}]
    assert "True:" in body["questions"][0]["instructions"]

    log2 = []
    c2 = mock(reply(json={"answers": [{"type": "choice", "name": "difficulty", "choice": "strong", "confidence": 0.6,
                                        "probabilities": [{"value": "light", "probability": 0.3},
                                                          {"value": "strong", "probability": 0.7}]}]}), log2)
    assert run(decisions.route(OA, "derive eq 3", "T", c2)) == "strong"
    q = json.loads(log2[0].content)["questions"][0]
    assert q["type"] == "choice" and [x["value"] for x in q["choices"]] == ["light", "strong"]


def test_published_version_question_is_defined_for_both_apis():
    for u, body in ((OR, {"answers": {"published_version": {"type": "noul", "noul": 0.2}}}),
                    (OA, {"answers": [{"type": "predicate", "name": "published_version", "probability": 0.2}]})):
        log = []
        assert run(decisions.published_version(u, OURS, CAND, mock(reply(json=body), log))) == 0.2
        assert "published_version" in log[0].content.decode()


# ---------------- answers that are not answers ----------------
@pytest.mark.parametrize("answer", [
    {"type": "refusal"},                       # refused
    None,                                      # missing
    {"type": "choice", "choice": "true"},      # wrong type
    {"type": "noul", "noul": 1.7},             # not a probability
    {"type": "noul", "noul": True},            # a bool is not a number here
    {"type": "noul", "noul": "0.9"},
])
def test_openrouter_not_answered(answer):
    answers = {"same_work": answer} if answer is not None else {"other": {"type": "noul", "noul": 0.9}}
    with pytest.raises(NotAnswered):
        run(decisions.same_paper(OR, OURS, CAND, mock(reply(json={"answers": answers}))))


@pytest.mark.parametrize("answers", [
    [{"type": "refusal", "name": "same_work"}],
    [{"type": "refusal", "name": None}],
    [],                                                               # missing
    [{"type": "predicate", "name": "other", "probability": 0.9}],     # not our question
    [{"type": "predicate", "name": "same_work", "probability": -0.1}],
    [{"type": "predicate", "name": "same_work", "probability": 0.9},  # more answers than questions
     {"type": "predicate", "name": "x", "probability": 0.9}],
])
def test_openai_not_answered(answers):
    with pytest.raises(NotAnswered):
        run(decisions.same_paper(OA, OURS, CAND, mock(reply(json={"answers": answers}))))


def test_unanswered_route_goes_to_the_strong_model():
    c = mock(reply(json={"answers": {"difficulty": {"type": "choice", "choice": "medium"}}}))
    assert run(decisions.route(OR, "q", "T", c)) == "strong"
    c2 = mock(reply(json={"answers": [{"type": "refusal", "name": "difficulty"}]}))
    assert run(decisions.route(OA, "q", "T", c2)) == "strong"


@pytest.mark.parametrize("u", [OR, OA])
@pytest.mark.parametrize("respond,expect", [
    (reply(500, text="upstream down"), "500"),
    (reply(401, json={"error": {"message": "bad key"}}), "401"),
    (reply(200, text="<html>not json</html>"), ""),
    (reply(200, json=["not", "an", "object"]), ""),
    (reply(200, json={"no_answers": True}), ""),
])
def test_failed_calls_raise_a_clear_error(u, respond, expect):
    with pytest.raises(DecisionError) as e:
        run(decisions.same_paper(u, OURS, CAND, mock(respond)))
    assert not isinstance(e.value, NotAnswered)
    assert expect in str(e.value) and decisions.ADAPTERS[u.api].name in str(e.value)


def test_connection_error_raises():
    def boom(req):
        raise httpx.ConnectError("no route")
    with pytest.raises(DecisionError, match="ConnectError"):
        run(decisions.same_paper(OR, OURS, CAND, mock(boom)))


def test_no_key_makes_no_request():
    log = []
    with pytest.raises(DecisionError):
        run(decisions.same_paper(Use("openai", "gpt-6-luna", ""), OURS, CAND, mock(reply(json={}), log)))
    assert log == []


# ---------------- settings ----------------
def test_keys_come_only_from_the_same_service(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    cfg = {"jev": {"api_key": "env:SNOWLIT_TEST_UNSET"},
           "providers": {"x": {"type": "openai", "base_url": "https://api.openai.com/v1", "api_key": "oa-conn"},
                         "y": {"type": "openai", "base_url": "https://evil.example/openrouter.ai", "api_key": "no"},
                         "or": {"type": "openai", "base_url": "https://openrouter.ai/api/v1", "api_key": "or-conn"}}}
    assert decisions.key_source(cfg, "openrouter") == ("or-conn", "connection:or")
    assert decisions.key_source(cfg, "openai") == ("oa-conn", "connection:x")
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")  # the default jev key is env:OPENROUTER_API_KEY
    assert decisions.key_source({"jev": {"api_key": "env:OPENROUTER_API_KEY"}}, "openrouter") == \
        ("from-env", "env:OPENROUTER_API_KEY")
    monkeypatch.delenv("OPENROUTER_API_KEY")
    cfg["jev"]["api_key"] = "jev-key"  # the older Jev key still counts, for OpenRouter only
    assert decisions.key_source(cfg, "openrouter") == ("jev-key", "jev")
    cfg["decisions"] = {"openai": {"api_key": "own"}}
    assert decisions.key_source(cfg, "openai") == ("own", "own")
    del cfg["providers"]["x"]
    cfg["decisions"] = {}
    assert decisions.key_source(cfg, "openai") == ("", "")  # never the OpenRouter key
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    assert decisions.key_source(cfg, "openai") == ("from-env", "env:OPENAI_API_KEY")


def test_old_jev_settings_are_read_as_openrouter_jev():
    base = {"jev": {"enabled": True, "verify_bib": True, "route_chat": False, "api_key": "k",
                    "model": "typesafe/jev-1.14", "accept_threshold": 0.85, "light": "a", "strong": "b"}}
    u = decisions.use(base, "verify")
    assert (u.api, u.model, u.key, u.threshold) == ("openrouter", "typesafe/jev-1.14", "k", 0.85)
    assert decisions.use(base, "route") is None
    assert decisions.use({"jev": {**base["jev"], "enabled": False}}, "verify") is None
    r = decisions.use({"jev": {**base["jev"], "route_chat": True}}, "route")
    assert (r.api, r.light, r.strong) == ("openrouter", "a", "b")
    assert decisions.use({}, "verify") is None  # default: off


def test_decision_settings_override_the_old_ones():
    jev = {"enabled": True, "verify_bib": True, "api_key": "k", "accept_threshold": 0.85}
    assert decisions.use({"jev": jev, "decisions": {"verify": {"api": "off"}}}, "verify") is None
    u = decisions.use({"jev": jev, "decisions": {"verify": {"api": "openai", "model": "", "threshold": 0.95},
                                                 "openai": {"api_key": "oa"}}}, "verify")
    assert (u.api, u.model, u.key, u.threshold) == ("openai", "gpt-6-luna", "oa", 0.95)
    u2 = decisions.use({"jev": jev, "decisions": {"verify": {"api": "openrouter", "model": "google/gemini-decision-1",
                                                             "threshold": None}}}, "verify")
    assert (u2.model, u2.threshold, u2.key) == ("google/gemini-decision-1", 0.85, "k")
    u3 = decisions.use({"decisions": {"route": {"api": "openrouter"}}, "jev": {"light": "l", "strong": "s"}}, "route")
    assert (u3.light, u3.strong) == ("l", "s")  # the connections stay where the settings screen keeps them
    with pytest.raises(DecisionError):
        decisions.use({"decisions": {"verify": {"api": "nope"}}}, "verify")


def test_settings_api_keeps_old_jev_working_and_masks_decision_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    assert tc.get("/api/decisions").json()["verify"] == {"api": "off"}
    s = tc.get("/api/settings").json()
    assert s["decisions"]["verify"]["api"] == "" and s["jev"]["enabled"] is False
    # the settings screen of 0.2 writes only the jev section
    tc.put("/api/settings", json={"jev": {**s["jev"], "enabled": True}})
    info = tc.get("/api/decisions").json()
    assert info["verify"]["api"] == "openrouter" and info["verify"]["threshold"] == 0.9
    assert {a["id"] for a in info["apis"]} == {"openrouter", "openai"}
    assert "gpt-6-luna" in next(a for a in info["apis"] if a["id"] == "openai")["models"]
    # a key of its own is stored in the secret store and masked, and a masked key sent back is kept
    s = tc.put("/api/settings", json={"decisions": {"openai": {"api_key": "sk-test-1234567890"},
                                                    "verify": {"api": "openai", "model": "", "threshold": 0.95}}}).json()
    assert s["decisions"]["openai"]["api_key"].startswith("••••")
    assert "sk-test" not in (tmp_path / "cfg.json").read_text(encoding="utf-8")
    tc.put("/api/settings", json=s)  # GET -> PUT of the same body changes nothing
    info = tc.get("/api/decisions").json()
    assert info["verify"] == {"api": "openai", "model": "gpt-6-luna", "threshold": 0.95, "check_every": False,
                              "choose_auto": False}
    assert next(a for a in info["apis"] if a["id"] == "openai")["key_source"] == "own"
    assert "sk-test" not in json.dumps(info)
    # the two 0.3 switches round-trip through the settings screen
    s = tc.put("/api/settings", json={"decisions": {"verify": {**s["decisions"]["verify"], "check_every": True,
                                                               "choose_auto": True}}}).json()
    assert s["decisions"]["verify"]["check_every"] is True and s["decisions"]["verify"]["choose_auto"] is True
    info = tc.get("/api/decisions").json()
    assert info["verify"]["check_every"] is True and info["verify"]["choose_auto"] is True
    server._state.clear()


def test_models_list_asks_openrouter_on_request():
    log = []
    c = mock(reply(json={"data": [{"id": "typesafe/jev-1.14"}, {"id": "google/gemini-decision-1"}]}), log)
    assert run(decisions.list_models({}, "openrouter", c)) == ["typesafe/jev-1.14", "google/gemini-decision-1"]
    assert "output_modalities=decisions" in str(log[0].url)
    assert run(decisions.list_models({}, "openai")) == ["gpt-6-luna"]  # no listing: the known model
    with pytest.raises(DecisionError):
        run(decisions.list_models({}, "openrouter", mock(reply(503, text="down"))))


# ---------------- the verifier through the resolver hook ----------------
VID = {"title": "Segment Anything Model for Videos", "type": "Inproceedings", "year": "2023", "venue": "X",
       "authors": ["Alexander Kirillov", "Eric Mintun"], "pages": "1-10", "procTitle": "Proc. X"}
VERIFY_CFG = {"decisions": {"verify": {"api": "openrouter", "model": "", "threshold": 0.9},
                            "openrouter": {"api_key": "k"}}}


def resolver_client(decide, log=None, record=VID):
    """dblp from a FakeDblp, the decision API from `decide`, everything else 404."""
    fake = FakeDblp({"conf/x/Y23": record})

    def handler(req):
        url = str(req.url)
        if log is not None:
            log.append(url)
        if url.startswith("https://sparql.dblp.org/"):
            return fake.response(req)
        if url.startswith(OR_URL):
            return decide(req)
        return httpx.Response(404, json={"status": "not found"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def resolve_with(answer, record=VID, doi="", cfg=VERIFY_CFG):
    from snowlit import service
    seen = []

    def decide(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"answers": {"same_work": answer}})
    r = service.make_resolver(cfg, resolver_client(decide, record=record))
    res = run(r.resolve(title="Segment Anything for Video", authors=["Alexander Kirillov"], doi=doi))
    return r, res, seen


def test_verifier_accepts_above_the_threshold_and_sees_candidate_authors():
    r, res, seen = resolve_with({"type": "noul", "noul": 0.95})
    assert res and res.status == "dblp" and res.record["dblp_key"] == "conf/x/Y23"
    assert seen[0]["state"]["candidate_record"]["authors"] == "Alexander Kirillov, Eric Mintun"


def test_verifier_below_the_threshold_leaves_a_candidate():
    r, res, _ = resolve_with({"type": "noul", "noul": 0.6})
    assert res is None and r.candidate["key"] == "conf/x/Y23" and r.candidate["jev_p"] == 0.6


def test_old_jev_settings_drive_the_verifier_hook():
    old = {"jev": {"enabled": True, "verify_bib": True, "api_key": "k", "model": "", "accept_threshold": 0.5}}
    r, res, seen = resolve_with({"type": "noul", "noul": 0.6}, cfg=old)
    assert res and res.record["dblp_key"] == "conf/x/Y23" and seen[0]["model"] == "~typesafe/jev-latest"


def test_verifier_output_never_reaches_the_bib_files(tmp_path):
    from snowlit import service
    from snowlit.storage import Library
    from tests.test_core import make_pdf
    lib = Library(tmp_path / "lib")
    p = lib.create_paper({"title": "Segment Anything for Video", "authors": ["Alexander Kirillov"]}, make_pdf())

    def decide(req):
        return httpx.Response(200, json={"answers": {"same_work": {"type": "noul", "noul": 0.95, "confidence": 0.5}}})
    cfg = {**VERIFY_CFG, "citekey_pattern": "{auth}{year}{title}", "protect_title": True}
    m = run(service.resolve_bib(lib, cfg, p["id"], client=resolver_client(decide)))
    assert m["bib"]["status"] == "dblp"
    bib = json.loads(next((tmp_path / "lib").rglob("bib.json")).read_text(encoding="utf-8"))
    ident = next((tmp_path / "lib").rglob("identity.json")).read_text(encoding="utf-8")
    # the answer is kept only as evidence of how the match was made (API, model, probability), never as data
    assert bib["match"]["verifier"] == {"by": "OpenRouter Decisions, ~typesafe/jev-latest", "p": 0.95}
    rest = json.dumps({k: v for k, v in bib.items() if k != "match"}) + ident
    assert "0.95" not in rest and "jev" not in rest and "noul" not in json.dumps(bib)


def test_refusal_is_not_a_score():
    r, res, _ = resolve_with({"type": "refusal"})
    assert res is None and r.candidate["key"] == "conf/x/Y23" and "jev_p" not in r.candidate
    assert any("OpenRouter" in n for n in r.notes)  # "couldn't ask", with the reason


def test_identifier_mismatch_wins_over_the_verifier():
    r, res, seen = resolve_with({"type": "noul", "noul": 0.99}, {**VID, "doi": "10.1/other"}, doi="10.1/ours")
    assert seen  # the verifier said yes...
    assert not (res and res.record.get("dblp_key") == "conf/x/Y23")  # ...and the record was still not taken
    assert r.candidate["reason"] == "id_mismatch"


def test_no_verifier_when_off_or_unknown():
    from snowlit import service
    for cfg in ({}, {"decisions": {"verify": {"api": "off"}}, "jev": {"enabled": True, "verify_bib": True}},
                {"decisions": {"verify": {"api": "nope"}}}):
        assert service.make_resolver(cfg, None).verify is None


def test_verifier_failure_never_moves_to_another_api(monkeypatch):
    from snowlit import service
    monkeypatch.setenv("OPENAI_API_KEY", "oa")  # another API with a key at hand must not be tried
    urls = []
    rr = service.make_resolver(VERIFY_CFG, resolver_client(lambda req: httpx.Response(503, text="down"), urls))
    assert run(rr.resolve(title="Segment Anything for Video", authors=["Alexander Kirillov"])) is None
    assert any(u.startswith(OR_URL) for u in urls) and not any("openai.com" in u for u in urls)
    assert rr.candidate["key"] == "conf/x/Y23" and "jev_p" not in rr.candidate
    assert any("503" in n for n in rr.notes)


# ---------------- chat routing ----------------
def test_chat_routing_uses_the_chosen_api(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from snowlit import config, server
    from snowlit.ai import features
    from tests.test_guard import make_pdf
    server._state.clear()
    c = config.load()
    c["providers"]["echo"] = {"type": "echo"}
    c["providers"]["echo2"] = {"type": "echo"}
    c["features"] = {k: "echo" for k in c["features"]}
    c["jev"].update(light="echo2", strong="echo")
    c["decisions"]["route"] = {"api": "openai", "model": ""}
    c["decisions"]["openai"] = {"api_key": "oa"}
    config.save(c)
    got = []

    async def fake_route(u, question, title, client=None):
        got.append(u)
        return "light"
    monkeypatch.setattr(decisions, "route", fake_route)
    lib = server.lib()
    pid = lib.create_paper({"title": "T"}, make_pdf())["id"]
    cid = features.new_chat(lib, pid)["id"]
    job = run(features.job_chat(lib, config.load(), pid, cid, "What is x?"))
    assert job.provider == "echo2" and got[0].api == "openai"
    assert any("OpenAI Decisions" in s for s in job.status)
    server._state.clear()


def test_a_model_chosen_for_the_paper_is_not_rerouted(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from snowlit import config, server
    from snowlit.ai import features
    from tests.test_guard import make_pdf
    server._state.clear()
    c = config.load()
    c["providers"]["echo"] = {"type": "echo"}
    c["providers"]["echo2"] = {"type": "echo"}
    c["features"] = {k: "echo" for k in c["features"]}
    c["jev"].update(light="echo2", strong="echo")
    c["decisions"]["route"] = {"api": "openai", "model": ""}
    c["decisions"]["openai"] = {"api_key": "oa"}
    config.save(c)
    asked = []

    async def fake_route(u, question, title, client=None):
        asked.append(question)
        return "light"
    monkeypatch.setattr(decisions, "route", fake_route)
    lib = server.lib()
    pid = lib.create_paper({"title": "T"}, make_pdf())["id"]
    cid = features.new_chat(lib, pid)["id"]
    cfg = features.with_choice(config.load(), "chat", {"connection": "echo", "model": "big"})
    job = run(features.job_chat(lib, cfg, pid, cid, "What is x?", route=False))
    assert job.provider == "echo" and asked == [] and features.provider_conf(cfg, job)["model"] == "big"
    server._state.clear()


# ---------------- evaluation set (ROADMAP 23) ----------------
def _eval():
    spec = importlib.util.spec_from_file_location("eval_decisions", Path(__file__).parents[1] / "scripts" / "eval_decisions.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_evaluation_pairs_cover_the_cases():
    pairs = json.loads((FIX / "pairs.json").read_text(encoding="utf-8"))["pairs"]
    cats = {p["category"] for p in pairs}
    assert {"same_work", "renamed_published", "similar_different", "journal_extension", "preprint_record"} <= cats
    assert any(p["labels"]["same_work"] != p["labels"]["published_version"] for p in pairs)
    assert len({p["id"] for p in pairs}) == len(pairs)
    for p in pairs:
        assert set(p["labels"]) == {"same_work", "published_version"}
        assert p["ours"]["title"] and p["ours"]["arxiv_id"] and p["candidate"]["key"] and p["candidate"]["authors"]


def test_evaluation_runs_offline_from_recorded_responses():
    ev = _eval()
    rec = json.loads((FIX / "synthetic_openrouter.json").read_text(encoding="utf-8"))
    pairs = ev.load_pairs()
    probs, raw = run(ev.run_set(pairs, Use("openrouter", "synthetic", "replay"), client_for=ev.replay_clients(rec)))
    assert probs["wgan-renamed"]["same_work"] is None and "wgan-renamed" in raw["_errors"]  # refusal = abstain
    s = ev.score(pairs, probs, 0.9)
    assert (s["same_work"]["pairs"], s["same_work"]["negatives"], s["same_work"]["false_accepts"],
            s["same_work"]["abstains"]) == (16, 9, 1, 1)
    assert s["same_work"]["false_accept_rate"] == 0.111
    assert s["same_work"]["true_accepts"] == 5  # 0.88 on the renamed GAN is below 0.9
    assert (s["published_version"]["negatives"], s["published_version"]["false_accepts"]) == (10, 1)
    assert ev.score(pairs, probs, 0.95)["same_work"]["false_accepts"] == 0


def test_evaluation_script_needs_a_key_from_the_environment(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert _eval().main(["--api", "openai"]) == 2


# ---------------- code checks win; the published-version question ----------------
def test_a_grey_zone_hit_with_other_authors_is_never_accepted_and_not_asked():
    from snowlit.bib.resolver import Resolver
    asked = []

    async def yes(ours, h):
        asked.append(h["key"])
        return 0.99
    other = {**VID, "authors": ["Someone Else", "Another Person"]}
    r = Resolver(resolver_client(lambda req: httpx.Response(500), record=other), verify=yes)
    assert run(r.resolve(title="Segment Anything for Video", authors=["Alexander Kirillov"])) is None
    assert asked == [] and r.candidate["key"] == "conf/x/Y23" and r.candidate["reason"] == "author_mismatch"


def _published_client(decide, fake=None, log=None):
    from tests.test_published import live_client
    c = live_client(fake=fake, log=log)
    inner = c._transport.handler

    def handler(req):
        return decide(req) if str(req.url).startswith(OR_URL) else inner(req)
    c._transport.handler = handler
    return c


def _check_relation(tmp_path, answer, cfg=VERIFY_CFG):
    """The Crossref has-preprint relation (recorded live) is a candidate whose record agrees on title and first
    author: the decision model may confirm it."""
    from snowlit.storage import Library
    from tests.test_published import NNMPO, preprint
    L = Library(tmp_path)
    p = preprint(L, NNMPO, "2410.23858", ["Kentaro Hino", "Yuki Kurashige"])
    seen = []

    def decide(req):
        seen.append(json.loads(req.content))
        return answer(req) if callable(answer) else httpx.Response(200, json={"answers": {"published_version": answer}})
    c = _published_client(decide)
    m = run(service.check_upgrade(L, {**cfg, "citekey_pattern": "{auth}{year}{title}", "protect_title": True},
                                  p["id"], client=c))
    return L, m, seen


def test_published_version_question_confirms_a_candidate_that_passed_the_code_check(tmp_path):
    L, m, seen = _check_relation(tmp_path, {"type": "noul", "noul": 0.96})
    pub = m["bib"]["published"]
    assert seen and list(seen[0]["questions"]) == ["published_version"]
    assert seen[0]["state"]["candidate_record"]["doi"] == "10.1103/physrevresearch.7.023217"
    assert pub["status"] == "confirmed" and pub["target"]["jev_p"] == 0.96
    ev = next(s for s in pub["sources"] if s["source"] == "decision")
    assert ev["kind"] == "verified" and ev["answer"] == "found" and ev["p"] == 0.96
    assert ev["verifier"] == "OpenRouter Decisions, ~typesafe/jev-latest"
    assert L.get(m["id"])["bib"]["status"] == "arxiv"  # confirmed is not switched: the user picks the version
    rec = json.loads(next((tmp_path / "papers").rglob("bib.json")).read_text(encoding="utf-8"))
    assert "0.96" not in json.dumps(rec.get("record"))  # evidence only, never in the record


def test_a_low_or_missing_answer_keeps_it_a_candidate(tmp_path):
    _, m, _ = _check_relation(tmp_path, {"type": "noul", "noul": 0.3})
    pub = m["bib"]["published"]
    assert pub["status"] == "candidate"
    assert next(s for s in pub["sources"] if s["source"] == "decision")["answer"] == "none"
    _, m2, _ = _check_relation(tmp_path / "b", {"type": "refusal"})
    pub2 = m2["bib"]["published"]
    assert pub2["status"] == "candidate"
    d = next(s for s in pub2["sources"] if s["source"] == "decision")
    assert d["answer"] == "failed" and "p" not in d


def test_published_version_question_is_off_by_default(tmp_path):
    _, m, seen = _check_relation(tmp_path, {"type": "noul", "noul": 0.99}, cfg={})
    assert seen == [] and m["bib"]["published"]["status"] == "candidate"
    assert all(s["source"] != "decision" for s in m["bib"]["published"]["sources"])


def test_a_candidate_whose_record_disagrees_is_never_asked(tmp_path):
    from snowlit.bib.resolver import Evidence, PublishedCheck, Resolver
    asked = []

    async def yes(ours, c):
        asked.append(c)
        return 0.99
    r = Resolver(None, verify_published=yes)
    for checked in ("disagrees", "unchecked"):
        pc = PublishedCheck("candidate", "", {"doi": "10.1/x", "checked": checked},
                            (Evidence("crossref", "found", 0, "has-preprint", doi="10.1/x", checked=checked),), 0)
        assert run(r._verify_candidate(pc, {})) is pc
    assert asked == []


def test_dblp_grey_zone_asks_the_published_version_question(tmp_path):
    from tests.test_core import SAM_ICCV
    hit = dict(SAM_ICCV, title="Segment Anything Model")
    seen = []

    def decide(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"answers": {"published_version": {"type": "noul", "noul": 0.97}}})

    async def go():
        async with _published_client(decide, fake=FakeDblp({"conf/iccv/KirillovMRMRGXW23": hit})) as c:
            return await service.make_resolver(VERIFY_CFG, c).published_version(
                title="Segment Anything", arxiv_id="2304.02643", authors=["Alexander Kirillov"])
    d = run(go()).as_dict()
    assert list(seen[0]["questions"]) == ["published_version"]
    ev = next(s for s in d["sources"] if s["source"] == "dblp")
    assert ev["kind"] == "dblp_verified" and ev["p"] == 0.97 and ev["verifier"].startswith("OpenRouter Decisions")
    assert d["status"] == "confirmed"


@pytest.mark.parametrize("name,model,published_accepts", [("jev", "~typesafe/jev-latest", 5),
                                                          ("gemini", "google/gemini-decision-1", 4)])
def test_recorded_live_openrouter_runs_replay_through_the_adapter(name, model, published_accepts):
    """Responses recorded from OpenRouter on 2026-12-11 (scripts/eval_decisions.py --record): the real wire
    format, read by the adapter. At 0.9 neither model accepted a wrong pair."""
    ev = _eval()
    rec = json.loads((FIX / f"live_openrouter_{name}.json").read_text(encoding="utf-8"))
    assert rec["model"] == model and not rec["errors"]
    pairs = ev.load_pairs()
    probs, raw = run(ev.run_set(pairs, Use("openrouter", model, "replay"), client_for=ev.replay_clients(rec)))
    assert "_errors" not in raw
    s = ev.score(pairs, probs, 0.9)
    assert (s["same_work"]["false_accepts"], s["same_work"]["true_accepts"], s["same_work"]["positives"]) == (0, 7, 7)
    assert (s["published_version"]["false_accepts"], s["published_version"]["true_accepts"]) == (0, published_accepts)
    assert s["same_work"]["abstains"] == s["published_version"]["abstains"] == 0
    if name == "jev":  # the near miss: a journal extension under a new title, just below the threshold
        assert probs["dropout-jmlr"]["published_version"] == 0.89


def test_without_our_author_list_no_decision_model_accepts():
    from snowlit.bib.resolver import Resolver
    asked = []

    async def yes(ours, h):
        asked.append(h["key"])
        return 0.99
    r = Resolver(resolver_client(lambda req: httpx.Response(500)), verify=yes)
    assert run(r.resolve(title="Segment Anything for Video")) is None  # e.g. a PDF upload with no authors
    assert asked == [] and r.candidate["key"] == "conf/x/Y23"


def test_an_author_supplied_doi_of_another_work_blocks_the_published_version_question():
    from snowlit.bib.resolver import Evidence, PublishedCheck, Resolver
    asked = []

    async def yes(ours, c):
        asked.append(c)
        return 0.99
    pc = PublishedCheck("candidate", "", {"doi": "10.1/relation", "checked": "agrees"},
                        (Evidence("crossref", "found", 0, "has-preprint", doi="10.1/relation", checked="agrees"),
                         Evidence("arxiv", "found", 0, "doi", doi="10.1/authors-own", checked="disagrees")), 0)
    assert run(Resolver(None, verify_published=yes)._verify_candidate(pc, {})) is pc and asked == []


# ---------------- the choice question: which of several records is our paper ----------------
CANDS = [{"key": "conf/icccnt/Krichen23", "title": "Generative Adversarial Networks", "venue": "ICCCNT", "year": "2023",
          "type": "inproceedings", "authors": ["Moez Krichen"]}, CAND]


def test_choice_request_shapes_offer_opaque_values_and_none():
    log = []
    c = mock(reply(json={"answers": {"which_record": {"type": "choice", "choice": "c2",
                                                      "probabilities": {"c1": 0.02, "c2": 0.95, "none": 0.03}}}}), log)
    pk = run(decisions.choose(OR, OURS, CANDS, c))
    assert (pk.index, pk.probability) == (1, 0.95) and pk.probabilities == {0: 0.02, 1: 0.95, None: 0.03}
    body = json.loads(log[0].content)
    q = body["questions"]["which_record"]
    assert q["type"] == "choice" and set(q["criteria"]) == {"c1", "c2", "none"}
    # only public metadata, and no dblp key: the model sees c1/c2, code maps them back
    assert set(body["state"]["candidate_records"]) == {"c1", "c2"} and "key" not in body["state"]["candidate_records"]["c1"]
    assert body["state"]["candidate_records"]["c2"]["title"] == "Generative Adversarial Nets"

    log = []
    c = mock(reply(json={"answers": [{"type": "choice", "name": "which_record", "choice": "none", "confidence": 0.8,
                                      "probabilities": [{"value": "c1", "probability": 0.1},
                                                        {"value": "c2", "probability": 0.2},
                                                        {"value": "none", "probability": 0.7}]}]}), log)
    pk = run(decisions.choose(OA, OURS, CANDS, c))
    assert (pk.index, pk.probability) == (None, 0.7)
    q = json.loads(log[0].content)["questions"][0]
    assert q["type"] == "choice" and [x["value"] for x in q["choices"]] == ["c1", "c2", "none"]


@pytest.mark.parametrize("answer", [
    {"type": "refusal"},
    {"type": "choice", "choice": "c7", "probabilities": {"c7": 0.99}},  # not one of the values offered
    {"type": "choice", "choice": "conf/nips/GoodfellowPMXWOCB14"},     # a key is never an answer
    {"type": "noul", "noul": 0.9},
])
def test_a_choice_that_was_not_answered_raises_not_answered(answer):
    c = mock(reply(json={"answers": {"which_record": answer}}))
    with pytest.raises(NotAnswered):
        run(decisions.choose(OR, OURS, CANDS, c))


def test_a_pick_without_a_probability_has_none():
    c = mock(reply(json={"answers": {"which_record": {"type": "choice", "choice": "c1"}}}))
    pk = run(decisions.choose(OR, OURS, CANDS, c))
    assert pk.index == 0 and pk.probability is None


def test_choice_calls_are_logged_as_verify():
    from snowlit import usage
    c = mock(reply(json={"answers": {"which_record": {"type": "choice", "choice": "c2", "probabilities": {"c2": 0.9}}},
                         "usage": {"input_tokens": 520, "output_tokens": 21, "cost": 2.2e-05}}))
    run(decisions.choose(OR, OURS, CANDS, c))
    last = json.loads(usage.path().read_text(encoding="utf-8").splitlines()[-1])
    assert last["feature"] == "verify" and last["kind"] == "decision" and last["cost"] == 2.2e-05


def test_choice_settings_default_off_and_are_described():
    cfg = {"decisions": {"verify": {"api": "openrouter"}}}
    u = decisions.use(cfg, "verify")
    assert (u.check_every, u.choose_auto) == (False, False)
    cfg["decisions"]["verify"].update(check_every=True, choose_auto=True)
    u = decisions.use(cfg, "verify")
    assert (u.check_every, u.choose_auto) == (True, True)
    d = decisions.describe(cfg)["verify"]
    assert d["check_every"] is True and d["choose_auto"] is True
    assert decisions.use({"decisions": {"verify": {"api": "off", "check_every": True}}}, "verify") is None


def test_choice_set_replays_offline_and_never_takes_a_pick_without_a_probability():
    ev = _eval()
    cases = ev.load_choices()
    assert {c["category"] for c in cases} >= {"follow_up", "same_title", "none_of_these", "journal_extension"}
    assert any(c["answer"] is None for c in cases) and any(len(c["candidates"]) > 1 for c in cases)
    for name in ("synthetic_openrouter_choices.json", "synthetic_openai_choices.json"):
        rec = json.loads((FIX / name).read_text(encoding="utf-8"))
        picks, raw = run(ev.run_choices(cases, Use(rec["api"], rec["model"], "replay"),
                                        client_for=ev.replay_clients(rec)))
        assert picks["dropout-none"] is None and "dropout-none" in raw["_errors"]  # refusal
        assert picks["wgan-renamed"].index == 0 and picks["wgan-renamed"].probability is None
        s = ev.score_choices(cases, picks, 0.9)["which_record"]
        assert (s["right_picks"], s["false_picks"], s["picks_without_probability"], s["abstains"]) == (3, 0, 1, 1)
        assert ev.score_choices(cases, picks, 0.5)["which_record"]["false_picks"] == 1  # deeplab's 0.55 pick


@pytest.mark.parametrize("name,model,near_miss", [
    ("live_openrouter_choices_jev.json", "~typesafe/jev-latest", 0.70),
    ("live_openrouter_choices_gemini.json", "google/gemini-decision-1", 0.83),
])
def test_recorded_live_choice_runs_replay_through_the_adapter(name, model, near_miss):
    """which_record answers recorded from OpenRouter on 2026-12-11 (scripts/eval_decisions.py --choices --record):
    every pick carries a probability; at 0.9 every taken pick is right, and the one wrong pick (the Dropout journal
    paper for its arXiv preprint) stays below the threshold."""
    ev = _eval()
    rec = json.loads((FIX / name).read_text(encoding="utf-8"))
    assert rec["set"] == "choices" and rec["model"] == model and not rec["errors"]
    cases = ev.load_choices()
    picks, raw = run(ev.run_choices(cases, Use("openrouter", model, "replay"), client_for=ev.replay_clients(rec)))
    s = ev.score_choices(cases, picks, 0.9)["which_record"]
    assert (s["right_picks"], s["false_picks"], s["picks_without_probability"], s["abstains"]) == (5, 0, 0, 0)
    assert picks["dropout-none"].index == 0 and round(picks["dropout-none"].probability, 2) == near_miss
    assert ev.score_choices(cases, picks, near_miss - 0.01)["which_record"]["false_picks"] == 1

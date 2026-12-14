"""Token usage log: each provider's own usage report, unknown vs 0, the JSONL file and its monthly folding,
the settings endpoint and MCP, and the model/effort kept with stored answers."""
import asyncio
import json
import os
import stat
import sys
from datetime import datetime

import httpx
import pytest

from snowlit import usage
from snowlit.ai import features as F
from snowlit.ai import providers as P
from snowlit.ai.providers import Msg, make_provider

FAKE_CLAUDE = r'''#!PYTHON
import json, os, sys
sys.stdin.read()
def ev(o): print(json.dumps(o), flush=True)
ev({"type": "system", "subtype": "init", "model": "claude-opus-5-5"})
ev({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "OK"}}})
res = {"type": "result", "is_error": False, "result": "OK"}
if os.environ.get("FAKE_USAGE") == "1":
    res["usage"] = {"input_tokens": 3, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 2000,
                    "output_tokens": 42}
    res["modelUsage"] = {"claude-haiku-5-5": {"outputTokens": 5}, "claude-opus-5-5": {"outputTokens": 37}}
ev(res)
'''


@pytest.fixture
def fakeclaude(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    src = FAKE_CLAUDE
    if os.name == "nt":
        (d / "claude.py").write_text(src.replace("#!PYTHON", ""), encoding="utf-8")
        (d / "claude.cmd").write_text(f'@"{sys.executable}" "%~dp0claude.py" %*\r\n', encoding="utf-8")
    else:
        p = d / "claude"
        p.write_text(src.replace("#!PYTHON", "#!" + sys.executable), encoding="utf-8")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")
    return tmp_path


def events(p):
    async def go():
        return [e async for e in p.stream("sys", [Msg("user", "hi")])]
    return asyncio.run(go())


def usage_of(evs):
    u = [e for e in evs if e["t"] == "usage"]
    assert len(u) <= 1
    return u[0] if u else None


# ---------------------------------------------------------------- provider reports
def test_claude_cli_result_usage_counts_the_prompt_cache(fakeclaude, monkeypatch):
    monkeypatch.setenv("FAKE_USAGE", "1")
    u = usage_of(events(make_provider({"type": "claude_cli", "lean": True})))
    assert u == {"t": "usage", "input": 2103, "output": 42, "model": "claude-opus-5-5"}


def test_claude_cli_without_usage_is_unknown_not_zero(fakeclaude, monkeypatch):
    monkeypatch.delenv("FAKE_USAGE", raising=False)
    u = usage_of(events(make_provider({"type": "claude_cli", "lean": True})))
    assert u == {"t": "usage", "input": None, "output": None, "model": "claude-opus-5-5"}


def _mock(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(P.httpx, "AsyncClient", lambda *a, **k: real(transport=httpx.MockTransport(handler)))


def _sse(*objs):
    return "".join(f"data: {json.dumps(o)}\n\n" for o in objs) + "data: [DONE]\n\n"


def test_anthropic_usage_from_message_start_and_delta(monkeypatch):
    def handler(req):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(
            {"type": "message_start", "message": {"model": "claude-sonnet-5-5", "usage": {
                "input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 1}}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}},
            {"type": "message_delta", "usage": {"output_tokens": 25}},
            {"type": "message_stop"}))
    _mock(monkeypatch, handler)
    u = usage_of(events(make_provider({"type": "anthropic", "api_key": "k"})))
    assert u == {"t": "usage", "input": 100, "output": 25, "model": "claude-sonnet-5-5"}


def test_anthropic_without_usage_is_unknown(monkeypatch):
    _mock(monkeypatch, lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}})))
    u = usage_of(events(make_provider({"type": "anthropic", "api_key": "k", "model": "m1"})))
    assert u == {"t": "usage", "input": None, "output": None, "model": "m1"}


def test_openai_asks_for_usage_only_where_documented(monkeypatch):
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append((req.url.host, body.get("stream_options")))
        chunks = [{"model": "gpt-x-2026", "choices": [{"delta": {"content": "Hi"}}]}]
        if body.get("stream_options", {}).get("include_usage"):
            chunks.append({"model": "gpt-x-2026", "choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 0}})
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(*chunks))
    _mock(monkeypatch, handler)
    u = usage_of(events(make_provider({"type": "openai", "base_url": "https://api.openai.com/v1", "api_key": "k",
                                       "model": "gpt-x"})))
    assert u == {"t": "usage", "input": 7, "output": 0, "model": "gpt-x-2026"}  # 0 reported stays 0
    u = usage_of(events(make_provider({"type": "openai", "base_url": "https://openrouter.ai/api/v1", "api_key": "k",
                                       "model": "a/b"})))
    assert u["input"] == 7
    u = usage_of(events(make_provider({"type": "openai", "base_url": "http://localhost:11434/v1", "model": "llama"})))
    assert u == {"t": "usage", "input": None, "output": None, "model": "gpt-x-2026"}
    assert seen == [("api.openai.com", {"include_usage": True}), ("openrouter.ai", {"include_usage": True}),
                    ("localhost", None)]


def test_openai_reads_usage_a_server_sends_unasked(monkeypatch):
    _mock(monkeypatch, lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(
        {"choices": [{"delta": {"content": "Hi"}}], "usage": {"prompt_tokens": 4, "completion_tokens": 2}})))
    u = usage_of(events(make_provider({"type": "openai", "base_url": "http://127.0.0.1:8000/v1", "model": "local"})))
    assert u == {"t": "usage", "input": 4, "output": 2, "model": "local"}


def test_custom_cli_reports_nothing(tmp_path):
    p = make_provider({"type": "custom_cli", "command": f'"{sys.executable}" -c "print(1)"'})
    assert usage_of(events(p)) is None


# ---------------------------------------------------------------- the log file
def ts(y, m, d=15):
    return datetime(y, m, d, 12).timestamp()


def call(at, feature="summary", connection="codex", model="gpt-a", inp=100, out=10, **kw):
    usage.record(feature=feature, connection=connection, kind="chatgpt", model=model, effort=kw.get("effort"),
                 input=inp, output=out, seconds=1.0, ok=kw.get("ok", True), now=at)


def lines():
    return [json.loads(l) for l in usage.path().read_text(encoding="utf-8").splitlines()]


def test_append_one_line_per_call_with_unknown_kept_null():
    call(ts(2026, 12), effort="low")
    call(ts(2026, 12), inp=None, out=None)
    call(ts(2026, 12), inp=0, out=0)
    ls = lines()
    assert len(ls) == 3
    assert ls[0]["effort"] == "low" and ls[0]["input"] == 100 and ls[0]["ok"] is True
    assert ls[1]["input"] is None and ls[1]["output"] is None
    assert ls[2]["input"] == 0 and ls[2]["output"] == 0
    assert set(ls[0]) == {"at", "feature", "connection", "kind", "model", "effort", "input", "output", "seconds", "ok"}


def test_old_months_fold_into_monthly_totals():
    call(ts(2026, 8), inp=100, out=10)
    call(ts(2026, 8), inp=50, out=5)
    call(ts(2026, 8), inp=None, out=None)
    call(ts(2026, 8), feature="chat", inp=1, out=1)
    call(ts(2026, 9), inp=7, out=7)
    call(ts(2026, 11), inp=3, out=3)  # last month: kept as calls
    call(ts(2026, 12), inp=2, out=2)  # this month
    usage.fold(now=ts(2026, 12))
    t = usage.totals(now=ts(2026, 12))
    ls = lines()
    folded = [d for d in ls if "month" in d]
    assert len(ls) == 5 and len(folded) == 3  # Aug summary, Aug chat, Sep summary + Nov + Dec calls
    aug = next(d for d in folded if d["month"] == "2026-08" and d["feature"] == "summary")
    assert aug["calls"] == 3 and aug["input"] == 150 and aug["output"] == 15 and aug["unknown"] == 1
    assert t["this_month"]["total"]["calls"] == 1 and t["this_month"]["total"]["input"] == 2
    assert t["last_month"]["total"]["calls"] == 1 and t["months"] == {"this_month": "2026-12", "last_month": "2026-11"}
    a = t["all_time"]
    assert a["total"] == {"calls": 7, "input": 163, "output": 28, "unknown": 1, "seconds": 7.0, "cost": None}
    assert {f["feature"]: f["calls"] for f in a["by_feature"]} == {"summary": 6, "chat": 1}
    # folding again changes nothing, and a later month folds the folded lines with new old calls
    usage.fold(now=ts(2026, 12))
    assert lines() == ls
    usage.fold(now=ts(2027, 1))
    assert sum(1 for d in lines() if "month" in d) == 4  # Nov now folded too


def test_reported_cost_is_summed_and_survives_folding():
    for when, cost in ((ts(2026, 8), 0.001), (ts(2026, 8), None), (ts(2026, 12), 0.0005), (ts(2026, 12), 0.00025)):
        usage.record(feature="verify", connection="OpenRouter Decisions", kind="decisions", model="jev",
                     effort=None, input=10, output=1, seconds=1.0, now=when, cost=cost)
    call(ts(2026, 12))  # a priced-nothing call in another group
    usage.fold(now=ts(2026, 12))
    t = usage.totals(now=ts(2026, 12))
    aug = next(d for d in lines() if d.get("month") == "2026-08")
    assert aug["calls"] == 2 and aug["cost"] == 0.001
    by = {g["connection"]: g for g in t["this_month"]["by_model"]}
    assert by["OpenRouter Decisions"]["cost"] == 0.00075
    assert by[next(k for k in by if k != "OpenRouter Decisions")]["cost"] is None  # unknown, never 0
    assert t["all_time"]["total"]["cost"] == 0.00175
    assert {f["feature"]: f["cost"] for f in t["all_time"]["by_feature"]}["verify"] == 0.00175


def test_a_fold_with_no_reported_cost_has_no_cost_field():
    call(ts(2026, 8))
    usage.fold(now=ts(2026, 12))
    assert "cost" not in next(d for d in lines() if "month" in d)


def test_a_group_with_no_reports_stays_unknown():
    call(ts(2026, 12), connection="mycli", model=None, inp=None, out=None)
    g = usage.totals(now=ts(2026, 12))["this_month"]["by_model"][0]
    assert g["connection"] == "mycli" and g["input"] is None and g["output"] is None and g["unknown"] == 1


def test_a_write_folds_at_most_once_a_month(monkeypatch):
    call(ts(2026, 8))
    folds = []
    real = usage._fold_locked
    monkeypatch.setattr(usage, "_fold_locked", lambda now: (folds.append(now), real(now)))
    monkeypatch.setattr(usage, "_folded_for", None)
    call(ts(2026, 12))
    call(ts(2026, 12))
    assert len(folds) == 1 and "month" in lines()[0]


def test_a_log_that_cannot_be_written_does_not_fail(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(usage, "PATH_OVERRIDE", blocker / "usage.jsonl")  # parent is a file
    call(ts(2026, 12))  # no exception
    assert usage.totals(now=ts(2026, 12))["all_time"]["total"]["calls"] == 0


def test_log_lives_next_to_the_config_never_in_the_library(monkeypatch, tmp_path):
    monkeypatch.setattr(usage, "PATH_OVERRIDE", None)
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "c" / "config.json"))
    assert usage.path() == tmp_path / "c" / "usage.jsonl"


# ---------------------------------------------------------------- features, endpoint, stored answers
@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, server
    from tests.test_core import make_pdf
    server._state.clear()
    c = config.load()
    c["providers"]["echo"] = {"type": "echo", "model": "echo-1"}
    c["features"] = {k: "echo" for k in c["features"]}
    c["feature_models"] = {"summary": {"model": "echo-big", "effort": "high"}}
    config.save(c)
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    p = server.lib().create_paper({"title": "T"}, make_pdf())
    return tc, server, p["id"]


def ndjson(resp):
    return [json.loads(l) for l in resp.text.splitlines() if l.strip()]


def test_calls_are_logged_and_answers_keep_model_and_effort(app):
    tc, server, pid = app
    ev = ndjson(tc.post(f"/api/papers/{pid}/stream/summary3"))
    assert not any(e["t"] == "usage" for e in ev)  # the NDJSON protocol is unchanged
    done = ev[-1]["result"]
    assert done["provider"] == "echo" and done["model"] == "echo-big" and done["effort"] == "high"
    assert server.lib().read_blob(pid, "ai/summary3")["model"] == "echo-big"
    ch = tc.post(f"/api/papers/{pid}/chats").json()
    msgs = ndjson(tc.post(f"/api/papers/{pid}/chats/{ch['id']}/stream", json={"message": "q"}))[-1]["result"]["messages"]
    assert msgs[-1]["model"] == "echo-1" and "effort" not in msgs[-1]  # chat runs as the connection is set
    hl = tc.post(f"/api/papers/{pid}/ai/highlights").json()
    assert hl["model"] == "echo-1"
    note = ndjson(tc.post(f"/api/papers/{pid}/stream/translate-note", json={"text": "hello", "page": 1}))[-1]["result"]
    assert note["model"] == "echo-1"
    u = tc.get("/api/usage").json()
    by = {f["feature"]: f for f in u["this_month"]["by_feature"]}
    assert by["summary"]["calls"] == 1 and by["summary"]["input"] is None and by["summary"]["unknown"] == 1
    assert {"summary", "chat", "highlights", "translate"} <= set(by)
    models = {(g["connection"], g["model"]) for g in u["all_time"]["by_model"]}
    assert ("echo", "echo-big") in models and ("echo", "echo-1") in models
    entry = next(d for d in lines() if d["feature"] == "summary")
    assert entry["kind"] == "echo" and entry["effort"] == "high" and entry["ok"] is True


def test_refused_bib_change_makes_no_call_and_stores_no_model(app):
    tc, _, pid = app
    ch = tc.post(f"/api/papers/{pid}/chats").json()
    msgs = ndjson(tc.post(f"/api/papers/{pid}/chats/{ch['id']}/stream",
                          json={"message": "BibTeX의 연도를 2021로 바꿔줘"}))[-1]["result"]["messages"]
    assert msgs[-1]["provider"] == "snowlit" and "model" not in msgs[-1]
    assert not usage.path().exists()


def test_failed_call_is_logged_as_not_ok(app, monkeypatch):
    tc, _, pid = app

    async def boom(self, *a, **k):
        raise P.ProviderError("down")
        yield {}
    monkeypatch.setattr(P.EchoProvider, "stream", boom)
    ev = ndjson(tc.post(f"/api/papers/{pid}/stream/explain", json={"text": "x"}))
    assert ev[-1]["t"] == "error"
    assert lines()[-1]["ok"] is False and lines()[-1]["feature"] == "explain"


def test_connection_test_is_logged_as_test(app):
    tc, _, _ = app
    assert tc.post("/api/providers/test", json={"type": "echo", "_name": "echo"}).json()["ok"]
    assert lines()[-1]["feature"] == "test" and lines()[-1]["connection"] == "echo"


def test_failed_connection_test_is_logged_as_not_ok(app, monkeypatch):
    tc, _, _ = app

    async def half(self, *a, **k):  # some text, then the connection drops
        yield {"t": "delta", "text": "O"}
        raise P.ProviderError("connection reset")
    monkeypatch.setattr(P.EchoProvider, "stream", half)
    assert tc.post("/api/providers/test", json={"type": "echo", "_name": "echo"}).json()["ok"] is False
    assert lines()[-1]["feature"] == "test" and lines()[-1]["ok"] is False

    async def blank(self, *a, **k):  # an answer with no text fails as well
        yield {"t": "delta", "text": "  "}
    monkeypatch.setattr(P.EchoProvider, "stream", blank)
    assert tc.post("/api/providers/test", json={"type": "echo", "_name": "echo"}).json()["ok"] is False
    assert lines()[-1]["ok"] is False


def test_records_from_older_versions_still_load(app):
    tc, server, pid = app
    L = server.lib()
    L.write_blob(pid, "ai/summary3", {"text": "old", "provider": "codex", "at": 1.0})
    ch = tc.post(f"/api/papers/{pid}/chats").json()
    store = L.read_blob(pid, "ai/chats")
    chats = store["chats"]
    chats[0]["messages"] = [{"role": "user", "content": "q", "at": 1.0},
                            {"role": "assistant", "content": "a", "provider": "codex", "at": 1.0}]
    L.write_blob(pid, "ai/chats", store)
    assert tc.get(f"/api/papers/{pid}/ai").json()["summary3"] == {"text": "old", "provider": "codex", "at": 1.0}
    msgs = ndjson(tc.post(f"/api/papers/{pid}/chats/{ch['id']}/stream", json={"message": "next"}))[-1]["result"]["messages"]
    assert len(msgs) == 4 and "model" not in msgs[1] and msgs[3]["model"] == "echo-1"


def test_answered_by_is_empty_outside_a_finish_and_after_it():
    assert F.answered_by() == {}
    job = F.Job("x", "s", [Msg("user", "u")])
    job.answered = {"model": "m", "effort": None}
    out = asyncio.run(F._finish(job, "text"))
    assert out == {"text": "text", "provider": "x", "model": "m"}
    assert F.answered_by() == {}


def test_mcp_get_usage(app):
    from snowlit import mcp_server as M
    tc, server, pid = app
    call(datetime.now().timestamp())

    async def go():
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://localhost")
        f = M.Snowlit(client)
        return await M.get_usage(f), await M.get_usage(f, "this_month")
    allp, this = asyncio.run(go())
    assert set(allp) == {"months", "this_month", "last_month", "all_time"}
    assert this["total"]["calls"] == 1 and this["by_model"][0]["model"] == "gpt-a"


def test_decision_api_calls_are_logged_as_verify_or_route():
    from snowlit.ai import decisions as D
    replies = iter([
        {"answers": {"same_work": {"type": "noul", "noul": 0.97}},
         "usage": {"input_tokens": 375, "output_tokens": 0, "cost": 3.75e-05, "is_byok": False}},
        {"answers": {"difficulty": {"type": "choice", "choice": "light"}}, "usage": {"input_tokens": 30, "output_tokens": 1}},
    ])

    def handler(req):
        return httpx.Response(200, json=next(replies))

    u = D.Use("openrouter", "~typesafe/jev-latest", "k", 0.9)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return (await D.same_paper(u, {"title": "A"}, {"title": "A"}, client=c),
                    await D.route(u, "what is x?", "T", client=c))
    assert asyncio.run(go()) == (0.97, "light")
    v, r = lines()[-2:]
    assert v["feature"] == "verify" and v["kind"] == "decision" and v["connection"] == "OpenRouter Decisions"
    assert v["model"] == "~typesafe/jev-latest" and v["input"] == 375 and v["output"] == 0 and v["cost"] == 3.75e-05
    assert v["ok"] is True and v["effort"] is None
    assert r["feature"] == "route" and r["input"] == 30 and r["output"] == 1 and "cost" not in r


def test_failed_decision_calls_are_logged_too():
    from snowlit.ai import decisions as D
    u = D.Use("openai", "gpt-6-luna", "k", 0.9)

    async def go(handler):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await D.same_paper(u, {"title": "A"}, {"title": "A"}, client=c)
    with pytest.raises(D.DecisionError):
        asyncio.run(go(lambda req: httpx.Response(500, text="down")))
    d = lines()[-1]
    assert d["feature"] == "verify" and d["connection"] == "OpenAI Decisions" and d["ok"] is False
    assert d["input"] is None and d["output"] is None and "cost" not in d
    n = len(lines())
    with pytest.raises(D.DecisionError):  # nothing was sent without a key: nothing to log
        asyncio.run(D.same_paper(D.Use("openai", "gpt-6-luna", "", 0.9), {"title": "A"}, {"title": "A"}))
    assert len(lines()) == n


def test_junk_lines_are_skipped_and_never_fail_a_call():
    usage.path().write_text('{"at": null}\n{"month": 5, "calls": "x"}\nnot json\n[1]\n{"at": "soon"}\n', encoding="utf-8")
    call(ts(2026, 12))
    t = usage.totals(now=ts(2026, 12))
    assert t["all_time"]["total"]["calls"] == 1


def test_reading_totals_never_rewrites_the_log():
    call(ts(2026, 8))
    call(ts(2026, 9))
    before = usage.path().read_bytes()
    usage.totals(now=ts(2027, 3))
    assert usage.path().read_bytes() == before


NEWER = ['{"at": %s, "feature": "chat", "connection": "x", "kind": "k", "model": "m", "input": 1, "output": 1, '
         '"seconds": 1.0, "ok": true, "cached_input": 9}\n',  # an old call with a field this version lacks
         '{"v": 2, "calls": [1, 2]}\n', 'not json at all\n', '{"at": "soon"}\n']


def test_a_fold_keeps_lines_it_does_not_understand_as_they_are():
    usage.path().write_text(NEWER[0] % ts(2026, 8) + "".join(NEWER[1:]), encoding="utf-8")
    call(ts(2026, 8))
    call(ts(2026, 12))  # a write in a later month folds August
    text = usage.path().read_text(encoding="utf-8")
    for line in [NEWER[0] % ts(2026, 8)] + NEWER[1:]:
        assert line in text
    folded = [d for d in lines_tolerant() if "month" in d]
    assert len(folded) == 1 and folded[0]["calls"] == 1 and folded[0]["feature"] == "summary"
    assert usage.totals(now=ts(2026, 12))["all_time"]["total"]["calls"] == 3  # the newer call line is still counted


def lines_tolerant():
    out = []
    for l in usage.path().read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return [d for d in out if isinstance(d, dict)]


def test_a_failing_fold_never_loses_the_call_being_written(monkeypatch):
    def boom(now):
        raise OSError("disk trouble")
    monkeypatch.setattr(usage, "_fold_locked", boom)
    call(ts(2026, 12))
    assert len(lines()) == 1


def test_a_fold_uses_its_own_temp_file_and_retries_a_held_target(monkeypatch):
    call(ts(2026, 8))
    usage.path().with_name("usage.jsonl.tmp").mkdir()  # a fixed temp name would collide with this
    real, tries = os.replace, []

    def flaky(a, b):
        tries.append(a)
        if len(tries) == 1:
            raise PermissionError("held by a sync app")
        return real(a, b)
    monkeypatch.setattr(os, "replace", flaky)
    assert usage.fold(now=ts(2026, 12)) is True
    assert len(tries) == 2 and tries[0] != usage.path().with_name("usage.jsonl.tmp")
    assert "month" in lines()[0]
    assert sorted(p.name for p in usage.path().parent.iterdir() if "tmp" in p.name) == ["usage.jsonl.tmp"]


def test_a_fold_waits_for_no_one_and_appends_still_land_while_another_process_folds(monkeypatch):
    call(ts(2026, 8))
    lock = usage.path().with_name("usage.jsonl.lock")
    lock.touch()  # another process is folding
    monkeypatch.setattr(usage, "APPEND_WAIT", 0.05)
    assert usage.fold(now=ts(2026, 12)) is False and "month" not in lines()[0]
    call(ts(2026, 12))
    assert len(lines()) == 2 and lock.exists()  # written anyway, and the other process's lock left alone
    os.utime(lock, (1, 1))  # a lock left by a process that died long ago is taken over
    assert usage.fold(now=ts(2026, 12)) is True and not lock.exists()


def test_a_stale_lock_that_cannot_be_removed_never_hangs_a_call(monkeypatch):
    from pathlib import Path
    call(ts(2026, 8))
    lock = usage.path().with_name("usage.jsonl.lock")
    lock.touch()
    os.utime(lock, (1, 1))
    real = Path.unlink

    def held(self, *a, **kw):  # antivirus or a sync app holding the lock file
        if self == lock:
            raise PermissionError("in use")
        return real(self, *a, **kw)
    monkeypatch.setattr(Path, "unlink", held)
    monkeypatch.setattr(usage, "APPEND_WAIT", 0.05)
    call(ts(2026, 12))
    assert len(lines()) == 2
    assert usage.fold(now=ts(2026, 12)) is False


def test_a_fold_gives_up_when_the_log_grew_meanwhile(monkeypatch):
    call(ts(2026, 8))
    import uuid as _uuid
    real = _uuid.uuid4

    def append_then_uuid():  # another process appends while this one folds
        with open(usage.path(), "a", encoding="utf-8") as f:
            f.write('{"at": %s}\n' % ts(2026, 12))
        return real()
    monkeypatch.setattr(usage.uuid, "uuid4", append_then_uuid)
    assert usage.fold(now=ts(2026, 12)) is False
    assert len(lines()) == 2 and "month" not in lines()[0]
    assert not [p for p in usage.path().parent.iterdir() if p.name.endswith(".tmp")]


def test_page_translations_and_equations_keep_the_model(app):
    import base64
    tc, server, pid = app
    first = ndjson(tc.post(f"/api/papers/{pid}/stream/translate-blocks", json={"page": 1}))[-1]["result"]
    again = ndjson(tc.post(f"/api/papers/{pid}/stream/translate-blocks", json={"page": 1}))[-1]
    assert first["blocks"] and first["model"] == "echo-1"  # the test PDF's page has paragraphs
    assert again.get("cached") and again["result"]["model"] == "echo-1"  # the cached read keeps the fields
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 16).decode()
    eq = tc.post(f"/api/papers/{pid}/ai/equation", json={"image": png, "page": 1, "rect": [0.1, 0.1, 0.2, 0.1]}).json()
    assert eq["model"] == "echo-1" and eq["cached"] is False
    hit = tc.post(f"/api/papers/{pid}/ai/equation", json={"image": png, "page": 1, "rect": [0.1, 0.1, 0.2, 0.1]}).json()
    assert hit["cached"] is True and hit["model"] == "echo-1"


def test_an_answer_cut_at_max_tokens_is_reported_and_only_a_whole_answer_job_refuses_it(monkeypatch):
    _mock(monkeypatch, lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(
        {"choices": [{"delta": {"content": "Hal"}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "length"}]},
        {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 4000}})))
    conf = {"type": "openai", "base_url": "http://127.0.0.1:8000/v1", "model": "local"}
    assert {"t": "cut"} in events(make_provider(conf))
    cfg = {"providers": {"x": conf}, "features": {}}
    job = F.Job(provider="x", system="s", messages=[Msg("user", "hi")])
    assert asyncio.run(F.run_job(cfg, job))["text"] == "Hal"  # a summary or a chat keeps what came
    job = F.Job(provider="x", system="s", messages=[Msg("user", "hi")], whole=True)
    logged = []
    monkeypatch.setattr(F.usage, "record", lambda **k: logged.append(k))
    with pytest.raises(P.ProviderError, match="4000"):
        asyncio.run(F.run_job(cfg, job))
    assert logged[-1]["ok"] is False and logged[-1]["output"] == 4000  # the call is still logged with its usage

"""The connection catalog: specs build the commands, model discovery is laid over the seed (and falls back to it),
programs are found on PATH, then in install folders, then at a typed path, and a feature's own model and effort
reach the provider call. Fake executables stand in for real programs; the network is mocked."""
import asyncio
import json
import os
import stat
import sys

import httpx
import pytest

from snowlit.ai import catalog as C
from snowlit.ai import features as F
from snowlit.ai import providers as P
from snowlit.ai.catalog import CLI, Model, Spec
from snowlit.ai.providers import Msg, make_provider

# A plain-text program: logs its arguments and stdin; `models` lists models; FAKE_MODE changes how it fails.
FAKE_AI = r'''#!PYTHON
import json, os, sys, time
args = sys.argv[1:]
log = os.environ["FAKE_LOG"]
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
mode = os.environ.get("FAKE_MODE", "")
if args[:1] == ["models"]:
    if mode == "fail":
        sys.exit(2)
    if mode == "slow":
        time.sleep(30)
    print("alpha\nbeta")
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    sys.exit(0 if mode != "signed-out" else 1)
data = sys.stdin.read()
print("answer:" + (args[-1] if "--arg" in args else data)[-20:])
'''


def make_exe(folder, name, src=FAKE_AI):
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":  # no shebangs: a .cmd shim, like the ones npm installs
        (folder / f"{name}.py").write_text(src.replace("#!PYTHON", ""), encoding="utf-8")
        (folder / f"{name}.cmd").write_text(f'@"{sys.executable}" "%~dp0{name}.py" %*\r\n', encoding="utf-8")
        return folder / f"{name}.cmd"
    p = folder / name
    p.write_text(src.replace("#!PYTHON", "#!" + sys.executable), encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


def calls(tmp_path):
    f = tmp_path / "log.jsonl"
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


@pytest.fixture
def env(tmp_path, monkeypatch):
    """An empty PATH and no install folders, so only what a test puts there is found."""
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setattr(C, "install_dirs", lambda: [])
    C.clear_cache()
    yield tmp_path
    C.clear_cache()


FAKE_SPEC = Spec("fake_cli", effort=True, seed=(Model("alpha", "Alpha", ("low", "high"), "low"), Model("gamma")),
                 cli=CLI(binary="fakeai", args=("ask", "--arg"), prompt="arg", model_flag="-m", effort_flag="--think",
                         discover=("models",), parse=lambda out: [Model(x) for x in out.split()],
                         auth_status=("auth", "status"), install_url="https://example.org/fakeai"))


@pytest.fixture
def fake_spec(monkeypatch):
    monkeypatch.setitem(C.SPECS, "fake_cli", FAKE_SPEC)
    return FAKE_SPEC


# ---------------------------------------------------------------- commands from specs
def test_claude_spec_builds_the_command():
    argv = make_provider({"type": "claude_cli", "model": "opus", "effort": "high"}).build(".", [])
    assert argv[:2] == ["claude", "-p"] and "--no-session-persistence" in argv
    assert argv[argv.index("--model") + 1] == "opus" and argv[argv.index("--effort") + 1] == "high"
    argv = make_provider({"type": "claude_cli", "command": "/opt/x/claude", "lean": True}).build(".", [])
    assert argv[0] == "/opt/x/claude" and "--model" not in argv and "--effort" not in argv
    assert "--system-prompt" in argv and argv.count("--no-session-persistence") == 1
    assert "--effort high" in P.preview({"type": "claude_cli", "effort": "high"})


def test_one_spec_is_enough_to_add_a_program(env, fake_spec):
    # Use a native executable for a multiline argument. Windows .cmd shims stop at the first newline.
    script = env / "fakeai.py"
    script.write_text(FAKE_AI, encoding="utf-8")
    command = f'"{sys.executable}" "{script}"'
    p = make_provider({"type": "fake_cli", "command": command, "model": "beta", "effort": "high"})
    assert isinstance(p, P.SpecCLI) and p.ready() == (True, "")

    async def run():
        return "".join([e["text"] async for e in p.stream("sys", [Msg("user", "hello there")]) if e["t"] == "delta"])
    assert asyncio.run(run()).startswith("answer:")
    argv = calls(env)[-1]
    assert argv[:4] == ["ask", "--arg", "-m", "beta"] and argv[4:6] == ["--think", "high"]
    assert argv[-1] == "sys\n\nhello there"  # prompt delivered as the last argument


def test_anthropic_sends_effort_only_when_set(monkeypatch):
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, text='data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"ok"}}\n\n')
    real = httpx.AsyncClient
    monkeypatch.setattr(P.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    for effort in ("", "low"):
        p = make_provider({"type": "anthropic", "api_key": "sk-test", "model": "claude-opus-5-5", "effort": effort})
        assert asyncio.run(p.complete("s", [Msg("user", "hi")])) == "ok"
    assert "output_config" not in bodies[0] and bodies[1]["output_config"] == {"effort": "low"}


# ---------------------------------------------------------------- model discovery
def test_discovered_models_are_laid_over_the_seed():
    seed = (Model("alpha", "Alpha", ("low", "high"), "low"), Model("gamma"))
    got = C.merge(seed, [Model("beta"), Model("alpha")])
    assert [m.id for m in got] == ["beta", "alpha", "gamma"]
    assert got[1] == Model("alpha", "Alpha", ("low", "high"), "low")  # what the seed knows is kept


def test_discovery_merges_caches_and_falls_back(env, fake_spec, monkeypatch):
    make_exe(env / "bin", "fakeai")
    monkeypatch.setenv("PATH", str(env / "bin"))
    r = asyncio.run(C.list_models({"type": "fake_cli"}))
    assert r["source"] == "discovered" and [m["id"] for m in r["models"]] == ["alpha", "beta", "gamma"]
    assert r["models"][0]["efforts"] == ["low", "high"] and r["models"][0]["default_effort"] == "low"
    n = len(calls(env))
    asyncio.run(C.list_models({"type": "fake_cli"}))
    assert len(calls(env)) == n  # cached for a few minutes
    for mode in ("fail", "slow"):
        C.clear_cache()
        monkeypatch.setenv("FAKE_MODE", mode)
        monkeypatch.setattr(C, "DISCOVER_SECONDS", 1)
        r = asyncio.run(C.list_models({"type": "fake_cli"}))
        assert r["source"] == "seed" and [m["id"] for m in r["models"]] == ["alpha", "gamma"] and not r["error"]
    # not installed: the seed, without running anything
    monkeypatch.setenv("PATH", str(env / "empty"))
    C.clear_cache()
    assert asyncio.run(C.list_models({"type": "fake_cli"}))["source"] == "seed"


def test_the_cache_is_bounded(monkeypatch):
    C.clear_cache()
    monkeypatch.setattr(C, "CACHE_SIZE", 3)
    for i in range(5):
        C._remember(("k", i), {"i": i})
    assert list(C._cache) == [("k", 2), ("k", 3), ("k", 4)]
    monkeypatch.setattr(C, "CACHE_SECONDS", -1)
    assert C._cached(("k", 4)) is None
    C.clear_cache()


def mock_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(C, "_http", lambda: real(transport=httpx.MockTransport(handler)))


def test_refresh_asks_the_service_again_and_a_plain_look_uses_the_kept_list(monkeypatch):
    C.clear_cache()
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(200, json={"data": [{"id": f"model-{len(calls)}"}]})
    mock_http(monkeypatch, handler)
    conf = {"type": "openai", "api_key": "k", "base_url": "https://example.org/v1"}
    ids = lambda r: [m["id"] for m in r["models"]]
    assert ids(asyncio.run(C.list_models(conf))) == ["model-1"]
    assert ids(asyncio.run(C.list_models(conf))) == ["model-1"] and len(calls) == 1
    assert ids(asyncio.run(C.list_models(conf, fresh=True))) == ["model-2"] and len(calls) == 2
    assert ids(asyncio.run(C.list_models(conf))) == ["model-2"]  # the fresh list is kept for the next look
    C.clear_cache()


def test_anthropic_models_come_with_their_effort_levels(monkeypatch):
    C.clear_cache()
    seen = []

    def handler(req):
        seen.append(req)
        eff = {"supported": True, **{lv: {"supported": lv != "max"} for lv in C.ANTHROPIC_EFFORTS}}
        return httpx.Response(200, json={"data": [
            {"id": "claude-new-1", "display_name": "Claude New", "capabilities": {"effort": eff}},
            {"id": "claude-old", "display_name": "Old", "capabilities": {"effort": {"supported": False}}}],
            "has_more": False})
    mock_http(monkeypatch, handler)
    r = asyncio.run(C.list_models({"type": "anthropic", "api_key": "sk-ant-x", "base_url": "https://api.anthropic.com"}))
    assert r["source"] == "api" and seen[0].headers["x-api-key"] == "sk-ant-x" and seen[0].url.path == "/v1/models"
    m = {x["id"]: x for x in r["models"]}
    assert m["claude-new-1"]["efforts"] == ["low", "medium", "high", "xhigh"] and m["claude-old"]["efforts"] == []
    assert "claude-opus-5-5" in m  # the seed stays under what the service listed
    assert all("sk-ant-x" not in str(k) for k in C._cache)  # the key itself is not kept in the cache key
    # couldn't ask: the seed and why, and nothing cached
    C.clear_cache()
    mock_http(monkeypatch, lambda req: httpx.Response(401, json={"error": "bad key"}))
    r = asyncio.run(C.list_models({"type": "anthropic", "api_key": "sk-ant-x"}))
    assert r["source"] == "seed" and "401" in r["error"] and r["models"] and not C._cache


def test_openai_compatible_models(monkeypatch):
    C.clear_cache()
    mock_http(monkeypatch, lambda req: httpx.Response(200, json={"data": [{"id": "z-model"}, {"id": "a-model", "name": "A"}]}))
    r = asyncio.run(C.list_models({"type": "openai", "base_url": "http://127.0.0.1:11434/v1", "api_key": ""}))
    assert [m["id"] for m in r["models"]] == ["a-model", "z-model"] and r["models"][0]["efforts"] == []
    C.clear_cache()


# ---------------------------------------------------------------- finding programs
def test_detection_order(env, monkeypatch):
    on_path, folder, typed = env / "on_path", env / "folder", env / "typed"
    make_exe(folder, "fakeai")
    monkeypatch.setattr(C, "install_dirs", lambda: [env / "missing", folder])
    exe, how = C.find_executable("fakeai")
    assert how == "folder" and os.path.dirname(exe) == str(folder)
    make_exe(on_path, "fakeai")
    monkeypatch.setenv("PATH", str(on_path))
    exe, how = C.find_executable("fakeai")
    assert how == "path" and os.path.dirname(exe) == str(on_path)
    t = make_exe(typed, "other-name")
    assert C.find_executable(str(t)) == (str(t), "typed")
    assert C.find_executable(str(typed / "nothing-here")) == (None, "")
    assert C.find_executable("not-installed-anywhere") == (None, "")


def test_providers_run_programs_found_in_install_folders(env, monkeypatch):
    folder = env / "folder"
    make_exe(folder, "fakeai")
    monkeypatch.setattr(C, "install_dirs", lambda: [folder])
    p = make_provider({"type": "custom_cli", "command": "fakeai {model}", "model": "m1"})
    assert p.ready() == (True, "")
    assert asyncio.run(p.complete("s", [Msg("user", "hi")])).startswith("answer:")


def test_detect_lists_programs_and_sign_in_by_exit_code(env, fake_spec, monkeypatch):
    executable = make_exe(env / "bin", "fakeai")
    monkeypatch.setenv("PATH", str(env / "bin"))
    row = next(r for r in asyncio.run(C.detect()) if r["kind"] == "fake_cli")
    assert row["installed"] and row["found_by"] == "path" and row["signed_in"] is True
    assert row["install_url"] == "https://example.org/fakeai"
    monkeypatch.setenv("FAKE_MODE", "signed-out")
    assert next(r for r in asyncio.run(C.detect()) if r["kind"] == "fake_cli")["signed_in"] is False
    claude = next(r for r in asyncio.run(C.detect()) if r["kind"] == "claude_cli")
    assert not claude["installed"] and claude["signed_in"] is None and claude["install_url"]
    # not on PATH: a full path typed in a connection of that kind is tried
    monkeypatch.setenv("PATH", str(env / "empty"))
    assert not next(r for r in asyncio.run(C.detect()) if r["kind"] == "fake_cli")["installed"]
    row = next(r for r in asyncio.run(C.detect({"x": {"type": "fake_cli", "command": str(executable)}}))
               if r["kind"] == "fake_cli")
    assert row["installed"] and row["found_by"] == "typed"


def test_sign_in_is_unknown_without_a_status_command(env):
    assert asyncio.run(C.signed_in(Spec("x", cli=CLI(binary="x")), "x")) is None


# ---------------------------------------------------------------- per-feature model and effort
def test_a_features_model_and_effort_reach_the_provider(monkeypatch):
    cfg = {"providers": {"codex": {"type": "chatgpt", "model": "", "effort": "medium"},
                         "fast": {"type": "claude_cli", "model": "haiku"}},
           "features": {"summary": "codex", "chat": "codex", "explain": "codex"},
           "feature_models": {"summary": {"model": "gpt-x", "effort": "high"}, "chat": {"model": "gpt-y", "effort": ""},
                              "explain": {"model": "", "effort": ""}}}
    seen = []

    class Spy:
        async def complete(self, system, messages, images=None, max_tokens=4000):
            return "ok"

        async def stream(self, system, messages, images=None, max_tokens=4000):
            yield {"t": "delta", "text": "ok"}

    monkeypatch.setattr(F, "make_provider", lambda conf: seen.append(conf) or Spy())
    asyncio.run(F.run_job(cfg, F._job(cfg, "summary", "s", [Msg("user", "x")])))
    assert seen[-1] == {"type": "chatgpt", "model": "gpt-x", "effort": "high"}

    async def drain(job):
        return [e async for e in F.stream_job(cfg, job)]
    asyncio.run(drain(F._job(cfg, "chat", "s", [Msg("user", "x")])))
    assert seen[-1] == {"type": "chatgpt", "model": "gpt-y", "effort": "medium"}  # empty effort: the connection's
    asyncio.run(drain(F._job(cfg, "explain", "s", [Msg("user", "x")])))
    assert seen[-1] == cfg["providers"]["codex"]
    # a chat Jev routed to another connection runs as that connection is set
    asyncio.run(F.run_job(cfg, F.Job("fast", "s", [Msg("user", "x")], feature="chat")))
    assert seen[-1] == {"type": "claude_cli", "model": "haiku"}
    assert cfg["providers"]["codex"] == {"type": "chatgpt", "model": "", "effort": "medium"}  # never changed in place


def test_settings_from_0_2_still_load_and_run_unchanged(tmp_path, monkeypatch):
    from snowlit import config
    path = tmp_path / "config.json"
    monkeypatch.setenv("SNOWLIT_CONFIG", str(path))
    old = {"library_dir": str(tmp_path / "lib"),
           "providers": {"codex": {"type": "chatgpt", "model": "", "effort": "medium"},
                         "claude": {"type": "claude_cli", "model": "sonnet", "command": "claude", "lean": True,
                                    "extra_args": ""}},
           "features": {"summary": "claude", "explain": "codex", "translate": "codex", "chat": "codex",
                        "highlights": "codex", "equation": "codex"}}
    path.write_text(json.dumps(old), encoding="utf-8")
    cfg = config.load()
    assert cfg["features"] == old["features"] and cfg["feature_models"] == {}
    assert cfg["providers"]["claude"] == old["providers"]["claude"]
    job = F._job(cfg, "summary", "s", [Msg("user", "x")])
    assert F.provider_conf(cfg, job) == old["providers"]["claude"]
    argv = make_provider(F.provider_conf(cfg, job)).build(".", [])
    assert argv[argv.index("--model") + 1] == "sonnet" and "--effort" not in argv
    # saving a feature's model keeps the rest as it was
    cfg = config.apply_update(cfg, {"feature_models": {"summary": {"model": "opus", "effort": "low"}}})
    config.save(cfg)
    again = config.load()
    assert again["feature_models"] == {"summary": {"model": "opus", "effort": "low"}} and again["features"] == old["features"]


# ---------------------------------------------------------------- endpoints
def test_catalog_endpoints(tmp_path, monkeypatch, env):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    cat = tc.get("/api/ai/catalog").json()
    assert cat["kinds"]["claude_cli"]["cli"]["binary"] == "claude" and cat["kinds"]["claude_cli"]["effort"]
    assert cat["kinds"]["openai"]["efforts"] == [] and "max" in cat["kinds"]["claude_cli"]["efforts"]
    assert {t["name"] for t in cat["templates"]} >= {"codex", "claude", "anthropic", "openrouter", "custom"}
    r = tc.post("/api/providers/models", json={"type": "claude_cli"}).json()
    assert r["source"] == "seed" and {m["id"] for m in r["models"]} == {"fable", "opus", "sonnet", "haiku"}
    assert tc.post("/api/providers/models", json={"type": "custom_cli"}).json()["models"] == []
    clis = tc.post("/api/ai/clis", json={"providers": {}}).json()
    assert [c["kind"] for c in clis] == ["claude_cli"] and not clis[0]["installed"]


def test_an_effort_in_old_extra_arguments_moves_into_the_field(tmp_path, monkeypatch):
    from snowlit import config
    path = tmp_path / "config.json"
    monkeypatch.setenv("SNOWLIT_CONFIG", str(path))
    path.write_text(json.dumps({"providers": {
        "a": {"type": "claude_cli", "model": "", "lean": True, "extra_args": "--effort low --fallback-model sonnet"},
        "b": {"type": "claude_cli", "extra_args": "--effort=high"},
        "c": {"type": "claude_cli", "effort": "max", "extra_args": "--effort low"}}}), encoding="utf-8")
    p = config.load()["providers"]
    assert p["a"]["effort"] == "low" and p["a"]["extra_args"] == "--fallback-model sonnet"
    assert p["b"]["effort"] == "high" and p["b"]["extra_args"] == ""
    assert p["c"]["effort"] == "max" and p["c"]["extra_args"] == "--effort low"  # set by the user: left alone
    argv = make_provider(p["a"]).build(".", [])
    assert argv.count("--effort") == 1 and argv[argv.index("--effort") + 1] == "low"


def test_a_saved_key_never_goes_to_an_address_being_typed(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, server
    c = config.load()
    c["providers"]["mine"] = {"type": "openai", "model": "", "api_key": "sk-saved-secret-1234",
                              "base_url": "https://api.example.org/v1"}
    config.save(c)
    server._state.clear()
    C.clear_cache()
    seen = []
    mock_http(monkeypatch, lambda req: seen.append(req) or httpx.Response(200, json={"data": [{"id": "m"}]}))
    tc = TestClient(server.app, base_url="http://localhost")
    masked = tc.get("/api/settings").json()["providers"]["mine"]
    assert tc.post("/api/providers/models", json={**masked, "_name": "mine"}).json()["models"][0]["id"] == "m"
    assert seen[-1].headers["authorization"] == "Bearer sk-saved-secret-1234"
    tc.post("/api/providers/models", json={**masked, "base_url": "https://api.exam", "_name": "mine"})
    assert seen[-1].url.host == "api.exam" and "authorization" not in seen[-1].headers
    C.clear_cache()


def test_a_connection_test_sends_a_saved_key_only_to_its_saved_address(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setenv("SOME_ENV_KEY", "sk-env-secret-5678")
    from fastapi.testclient import TestClient
    from snowlit import config, server
    c = config.load()
    c["providers"]["mine"] = {"type": "openai", "model": "m", "api_key": "sk-saved-secret-1234",
                              "base_url": "https://api.example.org/v1"}
    c["providers"]["env"] = {"type": "openai", "model": "m", "api_key": "env:SOME_ENV_KEY",
                             "base_url": "https://api.example.org/v1"}
    config.save(c)
    server._state.clear()
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n',
                              headers={"content-type": "text/event-stream"})
    real = httpx.AsyncClient
    monkeypatch.setattr(P.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler)))
    tc = TestClient(server.app, base_url="http://localhost")
    st = tc.get("/api/settings").json()["providers"]

    def test(name, **change):
        tc.post("/api/providers/test", json={**st[name], **change, "_name": name})
        return seen[-1]
    assert test("mine").headers["authorization"] == "Bearer sk-saved-secret-1234"  # saved address: saved key
    req = test("mine", base_url="https://other.example/v1")  # another address: no saved key
    assert req.url.host == "other.example" and "authorization" not in req.headers
    n = len(seen)  # another kind of service is another address too: no key, so nothing is sent
    r = tc.post("/api/providers/test", json={**st["mine"], "type": "anthropic", "base_url": "", "_name": "mine"}).json()
    assert r["ok"] is False and len(seen) == n
    req = test("mine", base_url="https://other.example/v1", api_key="sk-typed-new-0000")  # a key typed for it
    assert req.headers["authorization"] == "Bearer sk-typed-new-0000"
    req = test("env", base_url="https://other.example/v1")  # a saved env: reference stays home too
    assert "authorization" not in req.headers
    assert test("env").headers["authorization"] == "Bearer sk-env-secret-5678"
    server._state.clear()

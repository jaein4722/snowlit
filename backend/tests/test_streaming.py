"""Streaming + CLI customization tests. A fake `claude` executable emits the JSONL
event format of the real CLI so parsing can be tested without a login."""
import asyncio
import json
import os
import stat
import sys

import httpx
import pytest

from snowlit.ai import providers as P
from snowlit.ai.providers import Msg, ProviderError, make_provider, preview

FAKE_CLAUDE = r'''#!PYTHON
import json, os, sys
args = sys.argv[1:]
sys.stdin.read()
with open(os.environ["ARGS_LOG"], "w", encoding="utf-8") as log:
    log.write(json.dumps(args))
def ev(o): print(json.dumps(o), flush=True)
ev({"type": "system", "subtype": "init"})
if os.environ.get("FAKE_MODE") == "error":
    ev({"type": "result", "is_error": True, "result": "Not logged in"}); sys.exit(1)
if os.environ.get("FAKE_MODE") == "linger":  # an error, then the program keeps running
    import time
    with open(os.environ["ARGS_LOG"] + ".pid", "w", encoding="utf-8") as log:
        log.write(str(os.getpid()))
    ev({"type": "result", "is_error": True, "result": "Not logged in"}); time.sleep(60)
ev({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "thinking"}}})
for t in ["안녕", "하세요", " [p.2]"]:
    ev({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}}})
ev({"type": "assistant", "message": {"content": [{"type": "text", "text": "안녕하세요 [p.2]"}]}})
ev({"type": "result", "is_error": False, "result": "안녕하세요 [p.2]"})
'''


@pytest.fixture
def fakebin(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    for name, src in [("claude", FAKE_CLAUDE)]:
        if os.name == "nt":  # no shebangs: a .cmd shim, like the one npm installs for `claude`
            (d / f"{name}.py").write_text(src.replace("#!PYTHON", ""), encoding="utf-8")
            (d / f"{name}.cmd").write_text(f'@"{sys.executable}" "%~dp0{name}.py" %*\r\n', encoding="utf-8")
            continue
        p = d / name
        p.write_text(src.replace("#!PYTHON", "#!" + sys.executable), encoding="utf-8")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ARGS_LOG", str(tmp_path / "args.json"))
    return tmp_path


async def collect(p, images=None):
    evs = []
    async for e in p.stream("sys", [Msg("user", "hi")], images):
        evs.append(e)
    return evs


def deltas(evs):
    return "".join(e["text"] for e in evs if e["t"] == "delta")


def test_claude_stream_lean(fakebin, monkeypatch):
    p = make_provider({"type": "claude_cli", "lean": True, "model": "sonnet"})
    evs = asyncio.run(collect(p))
    assert deltas(evs) == "안녕하세요 [p.2]"
    args = json.loads((fakebin / "args.json").read_text(encoding="utf-8"))
    assert "--include-partial-messages" in args and "stream-json" in args
    assert "--strict-mcp-config" in args and "--no-session-persistence" in args
    assert args[args.index("--tools") + 1] == ""  # no tools without images
    asyncio.run(collect(p, images=[b"x"]))
    args = json.loads((fakebin / "args.json").read_text(encoding="utf-8"))
    assert args[args.index("--tools") + 1] == "Read"
    monkeypatch.setenv("FAKE_MODE", "error")
    with pytest.raises(ProviderError, match="Not logged in"):
        asyncio.run(collect(p))


def test_claude_never_saves_a_session(fakebin):
    """Every call runs in a new temporary folder: a saved session would leave one per call behind."""
    for conf in ({"type": "claude_cli", "lean": False}, {"type": "claude_cli", "lean": False, "extra_args": "--verbose"}):
        assert deltas(asyncio.run(collect(make_provider(conf)))) == "안녕하세요 [p.2]"
        args = json.loads((fakebin / "args.json").read_text(encoding="utf-8"))
        assert args.count("--no-session-persistence") == 1
        assert "--system-prompt" not in args  # agent mode keeps Claude Code's own prompt


def test_a_command_still_running_is_ended_when_reading_stops(fakebin, monkeypatch):
    import tempfile
    import time
    tmp = fakebin / "tmp"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    monkeypatch.setenv("FAKE_MODE", "linger")
    pidfile, running_at_cleanup = fakebin / "args.json.pid", []
    rmtree = tempfile.TemporaryDirectory._rmtree

    def check_then_rmtree(cls, *a, **kw):  # Windows can't remove the folder of a running program
        running_at_cleanup.append(pidfile.exists() and _alive(int(pidfile.read_text(encoding="utf-8"))))
        return rmtree.__func__(cls, *a, **kw)
    monkeypatch.setattr(tempfile.TemporaryDirectory, "_rmtree", classmethod(check_then_rmtree))
    t0 = time.time()
    with pytest.raises(ProviderError, match="Not logged in"):  # the error, not a failed folder cleanup
        asyncio.run(collect(make_provider({"type": "claude_cli"})))
    assert time.time() - t0 < 20  # ended, not waited for
    assert running_at_cleanup == [False]  # the program itself had ended (not just a .cmd shim)
    assert list(tmp.iterdir()) == []  # its working folder is gone (on Windows only once it has ended)


def _alive(pid: int) -> bool:
    if os.name == "nt":
        import subprocess
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                             encoding="oem", errors="replace").stdout  # the console's code page
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a child that ended but was not reaped yet is not running
        return os.waitpid(pid, os.WNOHANG) == (0, 0)
    except ChildProcessError:
        return True


def test_custom_cli_streams_stdout(tmp_path):
    p = make_provider({"type": "custom_cli", "command": f"{sys.executable} -c \"import sys; d=sys.stdin.read(); print('A'); print('B {{model}}'.format())\"",
                       "model": "m1"})
    assert deltas(asyncio.run(collect(p))) == "A\nB m1\n"  # {model} substituted
    echo = f"{sys.executable} -c \"import sys; print(sys.stdin.read())\""  # echoes the prompt back
    p2 = make_provider({"type": "custom_cli", "command": echo})
    assert "hi" in deltas(asyncio.run(collect(p2)))


def test_missing_cli_message():
    p = make_provider({"type": "claude_cli", "command": "definitely-not-installed-xyz"})
    assert p.ready() == (False, "'definitely-not-installed-xyz' 명령 없음")
    with pytest.raises(ProviderError, match="찾을 수 없습니다"):
        asyncio.run(collect(p))


def test_preview():
    s = preview({"type": "claude_cli", "lean": True, "extra_args": "--effort low"})
    assert s.startswith("claude -p --output-format stream-json") and "--effort low" in s and "<짧은 시스템 프롬프트>" in s
    assert preview({"type": "openai"}) is None
    with pytest.raises(ProviderError):
        preview({"type": "claude_cli", "extra_args": '"unclosed'})


def test_split_follows_the_users_shell():
    assert P._split("a 'b c' d\\ e", windows=False) == ["a", "b c", "d e"]
    # Windows: paths keep their backslashes; quotes group, \" is a literal quote
    assert P._split(r'C:\Tools\x.exe --a "C:\Program Files\y" \"q\" ""', windows=True) == [
        r"C:\Tools\x.exe", "--a", r"C:\Program Files\y", '"q"', ""]
    assert P._split(r'"ends in slash\\" x', windows=True) == ["ends in slash\\", "x"]
    with pytest.raises(ProviderError):
        P._split('"open', windows=True)


def _mock_async_client(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(P.httpx, "AsyncClient", lambda *a, **k: real(transport=httpx.MockTransport(handler)))


def test_openai_and_anthropic_sse(monkeypatch):
    def handler(req):
        body = json.loads(req.content)
        assert body["stream"] is True
        if "/chat/completions" in str(req.url):
            sse = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n" for t in ["Op", "en"]) + "data: [DONE]\n\n"
        else:
            sse = (f"event: message_start\ndata: {json.dumps({'type': 'message_start'})}\n\n" +
                   "".join(f"data: {json.dumps({'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': t}})}\n\n" for t in ["An", "th"]) +
                   f"data: {json.dumps({'type': 'message_stop'})}\n\n")
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    _mock_async_client(monkeypatch, handler)
    assert deltas(asyncio.run(collect(make_provider({"type": "openai", "base_url": "http://x/v1", "model": "m"})))) == "Open"
    assert deltas(asyncio.run(collect(make_provider({"type": "anthropic", "api_key": "k"})))) == "Anth"


def test_stream_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, server
    from tests.test_core import make_pdf
    server._state.clear()
    c = config.load()
    c["providers"]["echo"] = {"type": "echo"}
    c["features"] = {k: "echo" for k in c["features"]}
    config.save(c)
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    p = server.lib().create_paper({"title": "T"}, make_pdf())

    def events(resp):
        return [json.loads(l) for l in resp.text.splitlines() if l.strip()]

    ev = events(tc.post(f"/api/papers/{p['id']}/stream/summary3"))
    assert ev[0]["t"] == "status" and any(e["t"] == "delta" for e in ev) and ev[-1]["t"] == "done"
    again = events(tc.post(f"/api/papers/{p['id']}/stream/summary3"))
    assert again == [{"t": "done", "result": ev[-1]["result"], "cached": True}]
    ev = events(tc.post(f"/api/papers/{p['id']}/stream/translate", json={"text": "hello", "page": 1}))
    assert ev[-1]["t"] == "done"
    ch = tc.post(f"/api/papers/{p['id']}/chats").json()
    ev = events(tc.post(f"/api/papers/{p['id']}/chats/{ch['id']}/stream", json={"message": "질문"}))
    assert ev[-1]["t"] == "done" and len(ev[-1]["result"]["messages"]) == 2
    # errors come back in-band
    c = config.load(); c["features"]["explain"] = "nope"; config.save(c); server._state.clear()
    ev = events(tc.post(f"/api/papers/{p['id']}/stream/explain", json={"text": "x"}))
    assert ev[-1]["t"] == "error" and "nope" in ev[-1]["message"]
    # preview + test endpoints
    assert "claude -p" in tc.post("/api/providers/preview", json={"type": "claude_cli"}).json()["command"]
    st = tc.post("/api/providers/status", json={"providers": {
        "e": {"type": "echo"}, "k": {"type": "anthropic", "api_key": "env:SNOWLIT_TEST_UNSET_KEY"},
        "l": {"type": "openai", "base_url": "http://127.0.0.1:11434/v1"}, "bad": {"type": "nope"}}}).json()
    assert st["e"]["ready"] and st["l"]["ready"] and not st["bad"]["ready"]
    assert st["k"] == {"ready": False, "note": "환경 변수 SNOWLIT_TEST_UNSET_KEY 없음"}
    t = tc.post("/api/providers/test", json={"type": "echo"}).json()
    assert t["ok"] and t["first_token_seconds"] is not None
    # seen live: a routed model can stream nothing at all; that is a failed test, not "OK"
    from snowlit.ai import providers as P

    class Silent(P.Provider):
        async def stream(self, system, messages, images=None, max_tokens=4000):
            if False:
                yield {}
    P.TYPES["silent"] = Silent
    try:
        t = tc.post("/api/providers/test", json={"type": "silent"}).json()
        assert not t["ok"] and "빈 응답" in t["error"]
    finally:
        P.TYPES.pop("silent")
    server._state.clear()

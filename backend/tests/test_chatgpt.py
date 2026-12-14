"""Sign in with ChatGPT + Responses API, against mocked OpenAI endpoints.

Fixture shapes follow developers.openai.com/siwc/token-sharing-open-source
(sign-in, token reference, models and inference, errors and recovery).
The loopback callback listener is real; only outbound HTTP is mocked."""
import asyncio
import base64
import hashlib
import json
import os
import stat
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from snowlit import config
from snowlit.ai import chatgpt as G
from snowlit.ai.providers import Msg, ProviderError, make_provider

ISSUED = "oaiapp_test123"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": "k1", "alg": "RS256", "use": "sig"}
FULL_SCOPE = "chatgpt.tokens.use.direct email offline_access openid profile resource.invoke"


def sse(*events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


class FakeOpenAI:
    """Routes requests the way auth.openai.com / api.openai.com would."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.nonce = ""
        self.scope = FULL_SCOPE
        self.sub = "user-sub-1"
        self.refresh_mode = "ok"      # ok | invalid_grant | unavailable
        self.responses: list = []     # queued (status, body_or_sse) for POST /v1/responses
        self.rt = 0

    skew = 0  # seconds the auth server's clock is ahead of ours

    def id_token(self, aud=ISSUED, nonce=None):
        now = int(time.time()) + self.skew
        return jwt.encode({"iss": G.ISSUER, "aud": aud, "sub": self.sub, "email": "user@example.com",
                           "iat": now, "exp": now + 3600, "nonce": self.nonce if nonce is None else nonce},
                          KEY, algorithm="RS256", headers={"kid": "k1"})

    def tokens(self):
        self.rt += 1
        return {"access_token": f"at-{self.rt}", "refresh_token": f"rt-{self.rt}", "id_token": self.id_token(),
                "token_type": "Bearer", "expires_in": 3600, "scope": self.scope,
                "earliest_refresh_at": int(time.time()) + 60}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        form = dict(parse_qs(req.content.decode())) if req.method == "POST" and b"=" in req.content and not req.content.startswith(b"{") else {}
        form = {k: v[0] for k, v in form.items()}
        body = json.loads(req.content) if req.content.startswith(b"{") else form
        self.calls.append((req.method, url, body))
        if url == G.DISCOVERY_URL:
            # values as served by the real discovery document (checked 2026-11-30)
            return httpx.Response(200, json={"issuer": G.ISSUER, "jwks_uri": f"{G.ISSUER}/.well-known/jwks.json",
                                             "token_endpoint": G.TOKEN_URL, "authorization_endpoint": G.AUTHORIZE_URL,
                                             "revocation_endpoint": f"{G.ISSUER}/api/accounts/oauth/revoke",
                                             "id_token_signing_alg_values_supported": ["RS256"]})
        if url.endswith("/jwks.json"):
            return httpx.Response(200, json={"keys": [JWK]})
        if url == G.TOKEN_URL:
            if form["grant_type"] == "authorization_code":
                return httpx.Response(200, json=self.tokens())
            if self.refresh_mode == "invalid_grant":
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "expired"})
            if self.refresh_mode == "unavailable":
                return httpx.Response(503, json={"detail": "try later"})
            t = self.tokens()
            t.pop("id_token")
            return httpx.Response(200, json=t)
        if url.endswith("/api/accounts/oauth/revoke"):
            return httpx.Response(200)
        if url == f"{G.API_BASE}/models":
            return httpx.Response(200, json={"models": [
                {"slug": "gpt-6.1-sol", "display_name": "GPT-6.1 Sol", "visibility": "list"},
                {"slug": "internal-x", "display_name": "x", "visibility": "hide"},
                {"slug": "gpt-6-luna", "display_name": "GPT-6 Luna", "visibility": "list"}]})
        if url == f"{G.API_BASE}/responses":
            status, payload = self.responses.pop(0) if self.responses else (200, sse(
                {"type": "response.created", "response": {}},
                {"type": "response.output_item.added", "item": {"type": "reasoning"}},
                {"type": "response.output_text.delta", "delta": "Hello, "},
                {"type": "response.output_text.delta", "delta": "world!"},
                {"type": "response.completed", "response": {"status": "completed"}}))
            if isinstance(payload, str):
                return httpx.Response(status, text=payload, headers={"content-type": "text/event-stream", "x-request-id": "req_1"})
            return httpx.Response(status, json=payload, headers={"x-request-id": "req_1"})
        return httpx.Response(404, json={"detail": f"unexpected {url}"})

    def last(self, url_part):
        return [c for c in self.calls if url_part in c[1]][-1]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg" / "config.json"))
    monkeypatch.setattr(G, "_AUTH", G.ChatGPTAuth())
    monkeypatch.setattr(G, "CALLBACK_PORT", 0)  # any free port; never collide with a real login
    f = FakeOpenAI()
    real = httpx.AsyncClient
    monkeypatch.setattr(G, "_http", lambda **kw: real(transport=httpx.MockTransport(f)))
    return f


async def sign_in(fake: FakeOpenAI, **kw) -> dict:
    """Start sign-in, then hit the real loopback listener like the browser would."""
    r = await G.auth().start_browser(**kw)
    q = {k: v[0] for k, v in parse_qs(urlsplit(r["auth_url"]).query).items()}
    fake.nonce = q["nonce"]
    cb = {"code": "AUTH_CODE", "state": q["state"], "scope": FULL_SCOPE}
    if q["client_id"] == G.REGISTER_CLIENT_ID:
        cb["client_id"] = ISSUED
    async with httpx.AsyncClient(trust_env=False) as c:  # real HTTP to 127.0.0.1
        resp = await c.get(q["redirect_uri"], params=cb)
    return {"query": q, "callback": resp}


def collect(p, msgs=None, images=None):
    async def go():
        return [e async for e in p.stream("SYS", msgs or [Msg("user", "hi")], images)]
    return asyncio.run(go())


def test_sign_in_registration_and_returning(fake):
    async def go():
        first = await sign_in(fake)
        q = first["query"]
        assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Snowlit"
        assert q["ext_agent_host_id"].startswith("urn:uuid:")
        assert q["redirect_uri"].startswith("http://127.0.0.1:") and q["redirect_uri"].endswith("/auth/callback")
        assert q["scope"] == "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
        assert q["resource"] == "https://api.openai.com/v1" and q["code_challenge_method"] == "S256"
        assert first["callback"].status_code == 200 and "로그인했습니다" in first["callback"].text
        # code exchange: issued client id, PKCE verifier matching the challenge, same redirect + resource
        _, _, form = fake.last("/oauth/token")
        assert form["client_id"] == ISSUED and form["redirect_uri"] == q["redirect_uri"]
        assert form["resource"] == "https://api.openai.com/v1" and "client_secret" not in form
        digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        assert digest == q["code_challenge"]
        st = G.auth().status()
        assert st["logged_in"] and st["email"] == "user@example.com" and st["welcome"] and st["pending"] is None
        path = _SignIn()
        assert not (config.auth_dir() / "chatgpt.json").exists()  # in the secret store, not a token file
        store_file = config.config_path().parent / "secrets.json"  # tests use the file fallback
        if os.name != "nt":  # Windows has no mode bits; the user's profile folder is private to them
            assert stat.S_IMODE(os.stat(store_file).st_mode) == 0o600
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["client_id"] == ISSUED and saved["refresh_token"] == "rt-1" and "chatgpt.tokens.use.direct" in saved["scopes"]
        assert not G.auth().acknowledge_welcome()["welcome"]

        # sign out: revoke the refresh token, clear tokens, keep registration + host id
        out = await G.auth().logout()
        assert out["revoked"] is True and not out["logged_in"]
        _, _, rv = fake.last("/oauth/revoke")
        assert rv == {"token": "rt-1", "token_type_hint": "refresh_token", "client_id": ISSUED}
        saved2 = json.loads(path.read_text(encoding="utf-8"))
        assert "refresh_token" not in saved2 and "id_token" not in saved2
        assert saved2["client_id"] == ISSUED and saved2["host_id"] == q["ext_agent_host_id"]

        # returning sign-in reuses the issued client id and host id, no name hint
        again = await sign_in(fake)
        q2 = again["query"]
        assert q2["client_id"] == ISSUED and "agent_name_hint" not in q2
        assert q2["ext_agent_host_id"] == q["ext_agent_host_id"] and q2["login_hint"] == "user@example.com"
        assert G.auth().status()["logged_in"]
    asyncio.run(go())


def test_callback_guards(fake):
    async def go():
        r = await G.auth().start_browser()
        q = {k: v[0] for k, v in parse_qs(urlsplit(r["auth_url"]).query).items()}
        async with httpx.AsyncClient(trust_env=False) as c:
            bad = await c.get(q["redirect_uri"], params={"code": "x", "state": "forged", "client_id": ISSUED})
            assert bad.status_code == 400
            assert G.auth().status()["pending"]["error"] is None  # a forged state doesn't consume the attempt
            nf = await c.get(q["redirect_uri"].replace("/auth/callback", "/other"))
            assert nf.status_code == 404
            # new registration without an issued client id is incomplete
            res = await c.get(q["redirect_uri"], params={"code": "x", "state": q["state"]})
            assert res.status_code == 400 and "client_id" in res.text
        assert "client_id" in G.auth().status()["pending"]["error"]
        assert not G.auth().status()["logged_in"]
        # state is single-use
        with pytest.raises(ValueError):
            await G.auth().complete(f"http://127.0.0.1:1/auth/callback?code=x&state={q['state']}&client_id={ISSUED}")
    asyncio.run(go())


def test_paste_completion_and_bad_nonce(fake):
    async def go():
        r = await G.auth().start_browser()
        q = {k: v[0] for k, v in parse_qs(urlsplit(r["auth_url"]).query).items()}
        fake.nonce = "something-else"
        with pytest.raises(ValueError, match="nonce"):
            await G.auth().complete(f"{q['redirect_uri']}?code=c&state={q['state']}&client_id={ISSUED}")
        r = await G.auth().start_browser()
        q = {k: v[0] for k, v in parse_qs(urlsplit(r["auth_url"]).query).items()}
        fake.nonce = q["nonce"]
        st = await G.auth().complete(f"{q['redirect_uri']}?code=c&state={q['state']}&client_id={ISSUED}&scope=x")
        assert st["logged_in"]
    asyncio.run(go())


class _SignIn:
    """The stored ChatGPT sign-in, read and written like the file it used to be."""
    def read_text(self, encoding=None):
        from snowlit import secret_store
        return secret_store.get("chatgpt") or ""

    def write_text(self, text, encoding=None):
        from snowlit import secret_store
        secret_store.set("chatgpt", text)


def test_sign_in_moves_from_the_old_token_file(fake):
    old = config.auth_dir() / "chatgpt.json"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text(json.dumps({"client_id": ISSUED, "host_id": "urn:uuid:x"}), encoding="utf-8")
    assert G.auth().status()["registered"]
    assert json.loads(_SignIn().read_text(encoding="utf-8"))["client_id"] == ISSUED and not old.exists()


def test_clock_skew_and_earliest_refresh(fake):
    fake.skew = 4  # server clock slightly ahead: iat in our future must still validate
    asyncio.run(sign_in(fake))
    assert G.auth().status()["logged_in"]
    path = _SignIn()
    d = json.loads(path.read_text(encoding="utf-8"))
    assert d["earliest_refresh_at"] > time.time()
    d["expires_at"] = time.time() + 200  # inside the refresh margin, but refresh not allowed yet
    path.write_text(json.dumps(d), encoding="utf-8")
    n = len([c for c in fake.calls if c[1] == G.TOKEN_URL])
    assert asyncio.run(G.auth().access_token()) == "at-1"
    assert len([c for c in fake.calls if c[1] == G.TOKEN_URL]) == n
    d["earliest_refresh_at"] = 0
    path.write_text(json.dumps(d), encoding="utf-8")
    fake.refresh_mode = "unavailable"  # early refresh fails, current token still valid -> keep using it
    assert asyncio.run(G.auth().access_token()) == "at-1"


def test_declined_plan_scope(fake):
    fake.scope = "email openid profile offline_access"
    asyncio.run(sign_in(fake))
    st = G.auth().status()
    assert st["signed_in"] and not st["logged_in"]
    p = make_provider({"type": "chatgpt"})
    assert p.ready() == (False, "요금제 사용 권한 없음")
    with pytest.raises(ProviderError, match="권한"):
        collect(p)


def test_stream_request_shape_and_models(fake):
    asyncio.run(sign_in(fake))
    p = make_provider({"type": "chatgpt", "model": "", "effort": "low"})
    assert p.ready() == (True, "")
    evs = collect(p, [Msg("user", "q1"), Msg("assistant", "a1"), Msg("user", "q2")], images=[b"\x89PNG"])
    assert "".join(e["text"] for e in evs if e["t"] == "delta") == "Hello, world!"
    assert {"t": "status", "text": "생각 중…"} in evs
    _, _, body = fake.last("/v1/responses")
    assert body["model"] == "gpt-6.1-sol"  # first listed model when none is configured
    assert body["store"] is False and body["stream"] is True and body["instructions"] == "SYS"
    assert body["reasoning"] == {"effort": "low"}
    for banned in ("max_output_tokens", "temperature", "previous_response_id", "metadata"):
        assert banned not in body
    assert body["input"][1] == {"role": "assistant", "content": "a1"}
    assert body["input"][2]["content"][0] == {"type": "input_text", "text": "q2"}
    assert body["input"][2]["content"][1]["image_url"].startswith("data:image/png;base64,")
    assert [m["slug"] for m in asyncio.run(G.auth().models())] == ["gpt-6.1-sol", "gpt-6-luna"]


def test_refresh_rotation_and_terminal_errors(fake):
    asyncio.run(sign_in(fake))
    path = _SignIn()

    def expire():
        d = json.loads(path.read_text(encoding="utf-8"))
        d["expires_at"] = time.time() + 10
        path.write_text(json.dumps(d), encoding="utf-8")

    expire()
    assert asyncio.run(G.auth().access_token()) == "at-2"
    _, _, form = fake.last("/oauth/token")
    assert form == {"grant_type": "refresh_token", "client_id": ISSUED, "refresh_token": "rt-1",
                    "resource": "https://api.openai.com/v1"}  # no scope
    assert json.loads(path.read_text(encoding="utf-8"))["refresh_token"] == "rt-2"  # rotated token persisted
    assert asyncio.run(G.auth().access_token()) == "at-2"  # still fresh: no refresh

    expire()
    fake.refresh_mode = "unavailable"  # temporary: keep credentials
    with pytest.raises(ProviderError, match="503"):
        asyncio.run(G.auth().access_token())
    assert json.loads(path.read_text(encoding="utf-8"))["refresh_token"] == "rt-2"

    fake.refresh_mode = "invalid_grant"  # terminal: clear tokens, keep the registration
    with pytest.raises(ProviderError, match="다시 로그인"):
        asyncio.run(G.auth().access_token())
    d = json.loads(path.read_text(encoding="utf-8"))
    assert "refresh_token" not in d and d["client_id"] == ISSUED
    assert not G.auth().status()["logged_in"] and G.auth().status()["registered"]


def test_stream_errors(fake):
    asyncio.run(sign_in(fake))
    p = make_provider({"type": "chatgpt", "model": "gpt-6.1-sol"})
    fake.responses = [(200, sse({"type": "response.output_text.delta", "delta": "부분"},
                                {"type": "response.failed", "response": {"error": {
                                    "code": "subscription_sharing_usage_limit_exceeded", "message": "limit"}}}))]
    with pytest.raises(ProviderError, match="사용 한도") as e:
        collect(p)
    assert "chatgpt.com/settings/usage" in str(e.value)
    fake.responses = [(403, {"detail": "Region not permitted"})]  # pre-stream body without an error object
    with pytest.raises(ProviderError, match="403.*Region not permitted.*req_1"):
        collect(p)
    fake.responses = [(400, {"error": {"code": "subscription_sharing_unsupported_capability", "param": "tools",
                                       "message": "nope"}})]
    with pytest.raises(ProviderError, match=r"\(tools\)"):
        collect(p)
    fake.responses = [(200, sse({"type": "response.output_text.delta", "delta": "cut"}))]
    with pytest.raises(ProviderError, match="완료되지 않고"):
        collect(p)
    fake.responses = [(200, sse({"type": "response.incomplete", "response": {"incomplete_details": {"reason": "content_filter"}}}))]
    with pytest.raises(ProviderError, match="content_filter"):
        collect(p)
    # 401 -> one refresh, then retry succeeds
    fake.responses = [(401, {"error": {"code": "subscription_sharing_invalid_user", "message": "x"}})]
    assert "".join(e["text"] for e in collect(p) if e["t"] == "delta") == "Hello, world!"
    assert fake.last("/oauth/token")[2]["grant_type"] == "refresh_token"


def test_not_signed_in_and_migration(fake, tmp_path):
    p = make_provider({"type": "chatgpt"})
    assert p.ready() == (False, "ChatGPT 로그인 필요")
    with pytest.raises(ProviderError, match="로그인이 필요"):
        collect(p)
    config.save({"providers": {"codex": {"type": "codex_cli", "model": "gpt-5-codex", "command": "codex",
                                         "effort": "high", "extra_args": "-c x=y"}}})
    assert config.load()["providers"]["codex"] == {"type": "chatgpt", "model": "", "effort": "high"}
    assert config.DEFAULT["providers"]["codex"]["type"] == "chatgpt"


def test_auth_endpoints(fake):
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    # One event loop for every request, as in the real server: the sign-in listener lives on it.
    with TestClient(server.app, base_url="http://localhost") as tc:
        assert tc.get("/api/auth/chatgpt").json()["logged_in"] is False
        r = tc.post("/api/auth/chatgpt/login", json={}).json()
        assert r["auth_url"].startswith("https://auth.openai.com/api/accounts/authorize?") and r["pending"]["mode"] == "browser"
        assert tc.post("/api/auth/chatgpt/complete", json={"redirect_url": "http://127.0.0.1:1455/auth/callback"}).status_code == 400
        assert tc.post("/api/auth/chatgpt/cancel").json()["pending"] is None
        st = tc.post("/api/providers/status", json={"providers": {"codex": {"type": "chatgpt"}}}).json()
        assert st["codex"] == {"ready": False, "note": "ChatGPT 로그인 필요"}
        assert tc.post("/api/auth/chatgpt/logout").json()["logged_in"] is False
    server._state.clear()


def test_light_model_reads_the_catalog_descriptions(monkeypatch):
    import asyncio
    from snowlit.ai import chatgpt as C

    catalog = [
        {"slug": "big-1", "display_name": "Big", "description": "Fast, go-to model for coding and everyday work."},
        {"slug": "pro-1", "display_name": "Pro", "description": "Our most capable model for complex work."},
        {"slug": "small-1", "display_name": "Small", "description": "Fast and affordable model for easier tasks."},
        {"slug": "small-0", "display_name": "Old small", "description": "Legacy fast model for simpler tasks."},
    ]
    a = C.ChatGPTAuth.__new__(C.ChatGPTAuth)

    async def models():
        return catalog
    monkeypatch.setattr(a, "models", models, raising=False)
    assert asyncio.run(a.light_model()) == "small-1"
    catalog[2]["description"] = "Balanced model."
    assert asyncio.run(a.light_model()) == "big-1"  # no "affordable" one: the first current "fast" model
    for m in catalog:
        m["description"] = "Legacy model."
    assert asyncio.run(a.light_model()) == "big-1"  # nothing current: the account default


def test_saved_settings_from_before_codex_light_still_run_equations(tmp_path, monkeypatch):
    import json
    from snowlit import config
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"providers": {"codex": {"type": "chatgpt", "model": "", "effort": "medium"}},
                                "features": {"summary": "codex"}}), encoding="utf-8")
    monkeypatch.setenv("SNOWLIT_CONFIG", str(path))
    cfg = config.load()
    assert cfg["features"]["equation"] == "codex-light"
    assert cfg["providers"]["codex-light"] == {"type": "chatgpt", "model": "@light", "effort": "low"}
    path.write_text(json.dumps({"providers": {"codex": {"type": "chatgpt"}}, "features": {"equation": "codex"}}), encoding="utf-8")
    cfg = config.load()
    assert cfg["features"]["equation"] == "codex" and "codex-light" not in cfg["providers"]  # a choice is kept


def test_completed_event_reports_usage_and_the_model(fake):
    asyncio.run(sign_in(fake))
    fake.responses.append((200, sse(
        {"type": "response.output_text.delta", "delta": "Hi"},
        {"type": "response.completed", "response": {"status": "completed", "model": "gpt-6.1-sol-2026",
                                                    "usage": {"input_tokens": 120, "output_tokens": 9}}})))
    evs = collect(make_provider({"type": "chatgpt", "model": "@light"}))
    assert [e for e in evs if e["t"] == "usage"] == [{"t": "usage", "input": 120, "output": 9, "model": "gpt-6.1-sol-2026"}]
    evs = collect(make_provider({"type": "chatgpt", "model": "gpt-6-luna"}))  # no usage in the event: unknown
    assert [e for e in evs if e["t"] == "usage"] == [{"t": "usage", "input": None, "output": None, "model": "gpt-6-luna"}]

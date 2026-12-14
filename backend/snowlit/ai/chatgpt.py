"""Sign in with ChatGPT (ChatGPT plan usage) and the Responses API.

Follows OpenAI's documented flow for open-source / locally run apps
(https://developers.openai.com/siwc/token-sharing-open-source): dynamic client
registration, OAuth authorization code + PKCE with a 127.0.0.1 loopback callback,
ID-token validation, rotating refresh tokens, and streaming inference through the
public `POST https://api.openai.com/v1/responses` (never ChatGPT's backend-api).

No CLI binary is involved. Credentials are per machine, kept
in the OS secret store (secret_store.py, file fallback), never in the library folder.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import Any, AsyncIterator
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt

from .. import config, secret_store
from .providers import Msg, Provider, ProviderError, _sse, usage_event
from ..i18n import t as tr

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
DISCOVERY_URL = f"{ISSUER}/.well-known/openid-configuration"
API_BASE = "https://api.openai.com/v1"
RESOURCE = API_BASE
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
REGISTER_CLIENT_ID = "dynamic_agent_client"  # first-registration entrypoint only; never saved
APP_NAME = "Snowlit"
CALLBACK_PATH = "/auth/callback"
CALLBACK_PORT = 1455  # documented example port; another free port is used if it is taken
USAGE_URL = "https://chatgpt.com/settings/usage"
LOGIN_TIMEOUT = 600
REFRESH_MARGIN = 300  # refresh when the access token has less than this many seconds left
TERMINAL_REFRESH_ERRORS = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                           "refresh_token_invalidated", "refresh_token_reused"}
ID_TOKEN_LEEWAY = 10  # seconds of clock skew allowed on iat/exp (OpenAI's example uses a small tolerance)


def _http(**kw) -> httpx.AsyncClient:
    """All outbound HTTP goes through here (tests replace it with a MockTransport client)."""
    return httpx.AsyncClient(timeout=httpx.Timeout(kw.pop("timeout", 30), connect=15), **kw)


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _error_code(body: Any) -> tuple[str, str]:
    """(code, message) from an OAuth or Responses error body; tolerant of {"detail": ...}."""
    if not isinstance(body, dict):
        return "", str(body)[:300]
    err = body.get("error")
    if isinstance(err, dict):
        return str(err.get("code") or err.get("type") or ""), str(err.get("message") or "")
    if isinstance(err, str):
        return err, str(body.get("error_description") or "")
    return str(body.get("code") or ""), str(body.get("detail") or body.get("message") or "")


class ChatGPTAuth:
    """Server-wide ChatGPT sign-in. One active account; its issued client ID and this
    host's ID are kept across sign-outs so later sign-ins reuse the registration."""

    def __init__(self):
        self._pending: dict | None = None
        self._server: asyncio.base_events.Server | None = None
        self._timeout: asyncio.Task | None = None
        self._refresh_lock = asyncio.Lock()
        self._discovery: dict | None = None
        self._models: tuple[float, str, list] | None = None

    # ------------------------------------------------------------ storage
    # The sign-in (tokens, client id, host id) is one JSON value in the secret store (secret_store.py).
    # Versions up to 0.2 kept it in auth/chatgpt.json next to config.json: it moves on first use.
    STORE_NAME = "chatgpt"

    def _old_file(self) -> Path:  # not cached: SNOWLIT_CONFIG may change (tests)
        return config.auth_dir() / "chatgpt.json"

    def _load(self) -> dict:
        raw = secret_store.get(self.STORE_NAME)
        if raw:
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return {}
        old = self._old_file()
        try:
            d = json.loads(old.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}
        self._save(d)
        if old.parent.parent != Path(config.LEGACY_DIR).expanduser() or config.config_dir() == old.parent.parent:
            old.unlink(missing_ok=True)  # moved; an older version's own folder is left alone
        return d

    def _save(self, d: dict) -> None:
        secret_store.set(self.STORE_NAME, json.dumps(d))

    def _host_id(self, d: dict) -> str:
        if not d.get("host_id"):
            d["host_id"] = f"urn:uuid:{uuid.uuid4()}"
            self._save(d)
        return d["host_id"]

    # ------------------------------------------------------------ status
    def status(self) -> dict:
        d = self._load()
        signed_in = bool(d.get("refresh_token") or d.get("access_token"))
        plan = signed_in and PLAN_SCOPE in (d.get("scopes") or [])
        pe = self._pending
        return {
            "logged_in": plan,
            "signed_in": signed_in,  # signed in, but plan usage may not be granted
            "email": d.get("email") or "",
            "registered": bool(d.get("client_id")),
            "welcome": plan and not d.get("welcomed"),
            "usage_url": USAGE_URL,
            "pending": None if not pe else {
                "mode": "browser", "auth_url": pe.get("auth_url"), "error": pe.get("error"),
            },
        }

    def acknowledge_welcome(self) -> dict:
        d = self._load()
        if d:
            d["welcomed"] = True
            self._save(d)
        return self.status()

    # ------------------------------------------------------------ discovery
    async def discovery(self) -> dict:
        if not self._discovery:
            async with _http() as c:
                r = await c.get(DISCOVERY_URL)
                r.raise_for_status()
                self._discovery = r.json()
        return self._discovery

    # ------------------------------------------------------------ sign-in
    async def start_browser(self, new_account: bool = False, consent: bool = False) -> dict:
        await self.cancel()
        d = self._load()
        host_id = self._host_id(d)
        reuse = d.get("client_id") if not new_account else None
        state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        port = await self._listen()
        redirect_uri = f"http://127.0.0.1:{port}{CALLBACK_PATH}"
        params = {
            "client_id": reuse or REGISTER_CLIENT_ID,
            "ext_agent_host_id": host_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": SCOPES,
            "resource": RESOURCE,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
        }
        if reuse:
            if d.get("id_token"):
                params["id_token_hint"] = d["id_token"]
            if d.get("email"):
                params["login_hint"] = d["email"]
        else:
            params["agent_name_hint"] = APP_NAME
        if consent:
            params["prompt"] = "consent"
        auth_url = f"{AUTHORIZE_URL}?{urlencode(params)}"
        self._pending = {"state": state, "nonce": nonce, "verifier": verifier, "redirect_uri": redirect_uri,
                         "client_id": reuse, "subject": d.get("subject") if reuse else None,
                         "created": time.time(), "auth_url": auth_url, "error": None}
        self._timeout = asyncio.create_task(self._expire_later(state))
        return {**self.status(), "auth_url": auth_url}

    async def complete(self, redirect_url: str) -> dict:
        """Finish a sign-in from a pasted callback URL (browser on another computer)."""
        q = parse_qs(urlsplit(redirect_url.strip()).query)
        if not q:
            raise ValueError(tr("chatgpt.pasteNoCode"))
        ok, msg = await self._finish({k: v[0] for k, v in q.items()})
        if not ok:
            raise ValueError(msg)
        return self.status()

    async def cancel(self) -> dict:
        self._pending = None
        await self._stop_listener()
        return self.status()

    async def _expire_later(self, state: str):
        await asyncio.sleep(LOGIN_TIMEOUT)
        if self._pending and self._pending.get("state") == state:
            self._pending = {**self._pending, "error": tr("chatgpt.loginTimeout"), "state": None}
            await self._stop_listener()

    async def _finish(self, q: dict) -> tuple[bool, str]:
        pe = self._pending
        if not pe or not pe.get("state"):
            return False, tr("chatgpt.noPending")
        if not hmac.compare_digest(str(q.get("state") or ""), pe["state"]):
            return False, tr("chatgpt.stateMismatch")
        self._pending = {**pe, "state": None}  # single use from here on

        def fail(msg: str) -> tuple[bool, str]:
            self._pending = {**pe, "state": None, "error": msg}
            return False, msg

        try:
            if q.get("error"):
                if q["error"] == "access_denied":
                    return fail(tr("chatgpt.denied"))
                return fail(f"{q['error']}: {q.get('error_description', '')}".strip(": "))
            if not q.get("code"):
                return fail(tr("chatgpt.noCode"))
            client_id = pe["client_id"]
            got = q.get("client_id")
            if client_id:
                if got and got != client_id:
                    return fail(tr("chatgpt.otherClient"))
            else:
                if not got or got == REGISTER_CLIENT_ID:
                    return fail(tr("chatgpt.noClientId"))
                client_id = got
            async with _http() as c:
                r = await c.post(TOKEN_URL, data={
                    "grant_type": "authorization_code", "client_id": client_id, "code": q["code"],
                    "code_verifier": pe["verifier"], "redirect_uri": pe["redirect_uri"], "resource": RESOURCE})
            if r.status_code != 200:
                code, msg = _error_code(_json(r))
                return fail(tr("chatgpt.tokenExchange", status=r.status_code, code=code, message=msg).strip())
            tok = r.json()
            claims = await self._validate_id_token(tok.get("id_token") or "", client_id, pe["nonce"])
            if pe.get("subject") and claims.get("sub") != pe["subject"]:
                return fail(tr("chatgpt.otherAccount"))
            d = self._load()
            d.update({
                "issuer": ISSUER, "client_id": client_id, "subject": claims.get("sub"),
                "email": claims.get("email") or (claims.get("https://api.openai.com/profile") or {}).get("email") or "",
                "id_token": tok.get("id_token"), "access_token": tok.get("access_token"),
                "refresh_token": tok.get("refresh_token"), "token_type": tok.get("token_type", "Bearer"),
                "expires_at": time.time() + float(tok.get("expires_in") or 3600),
                "earliest_refresh_at": float(tok.get("earliest_refresh_at") or 0),
                "scopes": sorted((tok.get("scope") or "").split()), "saved_at": time.time(),
            })
            self._save(d)
            self._models = None
            self._pending = None
            if PLAN_SCOPE not in d["scopes"]:
                return True, tr("chatgpt.noPlanScope")
            return True, tr("chatgpt.signedIn")
        except Exception as e:  # network, invalid ID token, ...
            return fail(tr("chatgpt.loginFailed", error=e))
        finally:
            if self._pending is None or self._pending.get("error"):
                asyncio.get_running_loop().call_soon(lambda: asyncio.ensure_future(self._stop_listener()))

    async def _validate_id_token(self, id_token: str, client_id: str, nonce: str) -> dict:
        if not id_token:
            raise ValueError(tr("chatgpt.noIdToken"))
        disc = await self.discovery()
        async with _http() as c:
            r = await c.get(disc["jwks_uri"])
            r.raise_for_status()
            jwks = r.json()
        header = jwt.get_unverified_header(id_token)
        alg = header.get("alg")
        if alg not in set(disc.get("id_token_signing_alg_values_supported") or ["RS256"]) or alg == "none":
            raise ValueError(tr("chatgpt.badAlg", alg=alg))
        keys = [k for k in jwks.get("keys", []) if not header.get("kid") or k.get("kid") == header["kid"]]
        if not keys:
            raise ValueError(tr("chatgpt.noSigningKey"))
        key = jwt.PyJWK(keys[0], algorithm=alg)
        claims = jwt.decode(id_token, key.key, algorithms=[alg], audience=client_id, issuer=ISSUER,
                            leeway=ID_TOKEN_LEEWAY, options={"require": ["exp", "iss", "aud", "sub"]})
        if not hmac.compare_digest(str(claims.get("nonce") or ""), nonce):
            raise ValueError(tr("chatgpt.nonce"))
        return claims

    # ------------------------------------------------------------ loopback listener
    async def _listen(self) -> int:
        await self._stop_listener()
        try:
            self._server = await asyncio.start_server(self._on_callback, "127.0.0.1", CALLBACK_PORT)
        except OSError:
            self._server = await asyncio.start_server(self._on_callback, "127.0.0.1", 0)
        return self._server.sockets[0].getsockname()[1]

    async def _stop_listener(self):
        if self._timeout and self._timeout is not asyncio.current_task():
            self._timeout.cancel()
        self._timeout = None
        srv, self._server = self._server, None
        if srv:
            srv.close()

    async def _on_callback(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            target = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
            url = urlsplit(target[1] if len(target) > 1 else "/")
            if url.path != CALLBACK_PATH:
                await _respond(writer, 404, "Not found")
                return
            ok, msg = await self._finish({k: v[0] for k, v in parse_qs(url.query).items()})
            await _respond(writer, 200 if ok else 400, msg, ok)
        except Exception:
            try:
                await _respond(writer, 400, tr("chatgpt.badRequest"))
            except Exception:
                pass
        finally:
            writer.close()

    # ------------------------------------------------------------ tokens
    async def access_token(self, force_refresh: bool = False) -> str:
        async with self._refresh_lock:
            d = self._load()
            if not (d.get("access_token") or d.get("refresh_token")):
                raise ProviderError(tr("chatgpt.loginNeeded"))
            if PLAN_SCOPE not in (d.get("scopes") or []):
                raise ProviderError(tr("chatgpt.planNotAllowed"))
            now = time.time()
            still_valid = bool(d.get("access_token")) and float(d.get("expires_at") or 0) - now > 30
            if not force_refresh and d.get("access_token") and float(d.get("expires_at") or 0) - now > REFRESH_MARGIN:
                return d["access_token"]
            if not force_refresh and still_valid and now < float(d.get("earliest_refresh_at") or 0):
                return d["access_token"]  # the server asked us not to refresh yet
            if not d.get("refresh_token"):
                raise ProviderError(tr("chatgpt.expired"))
            try:
                async with _http(timeout=45) as c:
                    r = await c.post(TOKEN_URL, data={
                        "grant_type": "refresh_token", "client_id": d["client_id"],
                        "refresh_token": d["refresh_token"], "resource": RESOURCE})
            except httpx.HTTPError as e:
                if still_valid and not force_refresh:
                    return d["access_token"]  # early refresh failed; the current token still works
                raise ProviderError(tr("chatgpt.refreshNetwork", error=e))
            if r.status_code != 200:
                code, msg = _error_code(_json(r))
                if code in TERMINAL_REFRESH_ERRORS:
                    for k in ("access_token", "refresh_token", "expires_at", "scopes"):
                        d.pop(k, None)
                    self._save(d)
                    raise ProviderError(tr("chatgpt.expiredSettings"))
                if still_valid and not force_refresh:
                    return d["access_token"]
                raise ProviderError(tr("chatgpt.refreshFailed", status=r.status_code, code=code, message=msg).strip())
            tok = r.json()
            d["access_token"] = tok["access_token"]
            d["refresh_token"] = tok.get("refresh_token") or d["refresh_token"]
            d["expires_at"] = time.time() + float(tok.get("expires_in") or 3600)
            d["earliest_refresh_at"] = float(tok.get("earliest_refresh_at") or 0)
            if tok.get("scope"):
                d["scopes"] = sorted(tok["scope"].split())
            if tok.get("id_token"):
                d["id_token"] = tok["id_token"]
            d["saved_at"] = time.time()
            self._save(d)  # persist the rotated refresh token before anything uses it
            return d["access_token"]

    async def logout(self) -> dict:
        await self.cancel()
        d = self._load()
        revoked = None
        if d.get("refresh_token") and d.get("client_id"):
            revoked = False
            for attempt in range(3):
                try:
                    endpoint = (await self.discovery()).get("revocation_endpoint")
                    if not endpoint:
                        break
                    async with _http() as c:
                        r = await c.post(endpoint, data={"token": d["refresh_token"], "token_type_hint": "refresh_token",
                                                         "client_id": d["client_id"]})
                    if r.status_code == 200:
                        revoked = True
                        break
                    if r.status_code < 500:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.5 * (attempt + 1))
        for k in ("access_token", "refresh_token", "id_token", "expires_at", "scopes", "welcomed"):
            d.pop(k, None)
        if d:
            self._save(d)  # keep host_id, client_id, subject and email for the next sign-in
        self._models = None
        return {**self.status(), "revoked": revoked}

    # ------------------------------------------------------------ models
    async def models(self) -> list[dict]:
        token = await self.access_token()
        if self._models and self._models[1] == token and time.time() - self._models[0] < 600:
            return self._models[2]
        async with _http() as c:
            r = await c.get(f"{API_BASE}/models", headers={"authorization": f"Bearer {token}"})
        if r.status_code != 200:
            raise ProviderError(_describe(r.status_code, _json(r), r.headers))
        out = [{"slug": m["slug"], "display_name": m.get("display_name") or m["slug"],
                "description": m.get("description") or ""}
               for m in (r.json().get("models") or []) if m.get("visibility") == "list" and m.get("slug")]
        self._models = (time.time(), token, out)
        return out

    async def default_model(self) -> str:
        ms = await self.models()
        if not ms:
            raise ProviderError(tr("chatgpt.noModels"))
        return ms[0]["slug"]

    async def light_model(self) -> str:
        """The account's lightest current model, read from the catalog's own descriptions
        ("fast and affordable … for easier tasks"); legacy models are skipped. Falls back to the default."""
        current = [m for m in await self.models() if not _OLD.match(m.get("description") or "")]
        for pattern in (_LIGHT, _FAST):
            hit = next((m for m in current if pattern.search(m.get("description") or "")), None)
            if hit:
                return hit["slug"]
        return await self.default_model()


def _json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except Exception:
        return r.text[:500]


async def _respond(writer: asyncio.StreamWriter, status: int, msg: str, ok: bool = False):
    title = tr("chatgpt.loginTitle")
    body = (f"<!doctype html><meta charset=utf-8><title>{title}</title>"
            f"<body style='font:15px system-ui;max-width:520px;margin:15vh auto;line-height:1.6'>"
            f"<h2>{'✓ ' if ok else ''}{html.escape(title)}</h2><p>{html.escape(msg)}</p></body>").encode()
    reason = {200: "OK", 400: "Bad Request", 404: "Not Found"}.get(status, "OK")
    writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Type: text/html; charset=utf-8\r\n"
                 f"Content-Length: {len(body)}\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n".encode() + body)
    await writer.drain()


_ERROR_TEXT = {
    "subscription_sharing_usage_limit_exceeded": "chatgpt.usageLimit",
    "subscription_sharing_usage_unavailable": "chatgpt.usageUnavailable",
    "subscription_sharing_user_not_eligible": "chatgpt.notEligible",
    "subscription_sharing_invalid_user": "chatgpt.invalidUser",
    "subscription_sharing_user_unavailable": "chatgpt.userUnavailable",
    "subscription_sharing_route_not_supported": "chatgpt.routeUnsupported",
    "chatpass_v2_scope_not_authorized": "chatgpt.scopeDenied",
    "chatpass_v2_invalid_authorization_context": "chatgpt.scopeDenied",
}


def _describe(status: int | None, body: Any, headers: Any = None, param: str = "") -> str:
    code, msg = _error_code(body)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        param = param or str(body["error"].get("param") or "")
    rid = (headers or {}).get("x-request-id") if headers is not None else None
    text = tr(_ERROR_TEXT[code], url=USAGE_URL) if code in _ERROR_TEXT else None
    if code == "subscription_sharing_unsupported_capability":
        text = tr("chatgpt.unsupported", param=f" ({param})" if param else "")
    if not text:
        text = tr("chatgpt.error", status=f" {status}" if status else "", code=f" {code}" if code else "", message=msg or body)
    return tr("chatgpt.requestId", text=text, id=rid) if rid else text


LIGHT = "@light"  # model setting: the lightest current model in the account's catalog
_OLD = re.compile(r"(?i)^\s*(legacy|previous)")
_LIGHT = re.compile(r"(?i)affordable|easier tasks|lightweight|cheapest")
_FAST = re.compile(r"(?i)\bfast\b")


class ChatGPTPlan(Provider):
    """Responses API with the signed-in user's ChatGPT plan.

    conf: model ("" = first model the account lists, "@light" = lightest current one), effort ("" = model default).
    `max_tokens` is ignored: this route rejects max_output_tokens.
    """
    kind = "chatgpt"

    def ready(self):
        st = auth().status()
        if st["logged_in"]:
            return True, ""
        if st["signed_in"]:
            return False, tr("chatgpt.noPlanShort")
        return False, tr("chatgpt.loginNeededShort")

    def _body(self, model: str, system: str, messages: list[Msg], images: list[bytes] | None) -> dict:
        items: list[dict] = [{"role": m.role, "content": m.content} for m in messages]
        if images and items:
            last = len(items) - 1
            items[last] = {"role": "user", "content": [{"type": "input_text", "text": messages[-1].content}] + [
                {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(b).decode()}
                for b in images]}
        body: dict = {"model": model, "instructions": system, "input": items, "store": False, "stream": True}
        if self.conf.get("effort"):
            body["reasoning"] = {"effort": self.conf["effort"]}
        return body

    async def stream(self, system, messages, images=None, max_tokens=4000) -> AsyncIterator[dict]:
        a = auth()
        model = self.conf.get("model") or ""
        if model == LIGHT:
            model = await a.light_model()
        elif not model:
            model = await a.default_model()
        body = self._body(model, system, messages, images)
        first_401 = ""
        for attempt in (0, 1):
            try:
                token = await a.access_token(force_refresh=attempt == 1)
            except ProviderError as e:
                raise ProviderError(f"{first_401} → {e}" if first_401 else str(e))
            async with _http(timeout=300) as c:
                async with c.stream("POST", f"{API_BASE}/responses", json=body, headers={
                        "authorization": f"Bearer {token}", "accept": "text/event-stream"}) as r:
                    if r.status_code == 401 and attempt == 0:
                        await r.aread()
                        first_401 = _describe(401, _json(r), r.headers)
                        continue  # refresh once, then retry
                    if r.status_code >= 400:
                        await r.aread()
                        raise ProviderError(_describe(r.status_code, _json(r), r.headers))
                    completed = thinking = False
                    async for ev in _sse(r):
                        t = ev.get("type", "")
                        if t == "response.output_text.delta" and ev.get("delta"):
                            yield {"t": "delta", "text": ev["delta"]}
                        elif not thinking and (t.startswith("response.reasoning") or
                                               (t == "response.output_item.added" and (ev.get("item") or {}).get("type") == "reasoning")):
                            thinking = True
                            yield {"t": "status", "text": tr("ai.thinking")}
                        elif t == "response.completed":
                            completed = True
                            resp = ev.get("response") or {}
                            u = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
                            yield usage_event(u.get("input_tokens"), u.get("output_tokens"), resp.get("model") or model)
                        elif t == "response.failed":
                            resp = ev.get("response") or {}
                            raise ProviderError(_describe(None, {"error": resp.get("error") or {}}, r.headers))
                        elif t == "response.incomplete":
                            why = ((ev.get("response") or {}).get("incomplete_details") or {}).get("reason") or "unknown"
                            raise ProviderError(tr("chatgpt.incomplete", why=why))
                        elif t == "error":
                            raise ProviderError(_describe(None, {"error": ev.get("error") or ev}, r.headers))
                    if not completed:
                        raise ProviderError(tr("chatgpt.cutOff"))
                    return


_AUTH = ChatGPTAuth()


def auth() -> ChatGPTAuth:
    return _AUTH

"""AI backends behind one interface.

Every provider implements `stream()`, an async iterator of events:
    {"t": "delta", "text": "..."}   a piece of the answer
    {"t": "status", "text": "..."}  progress (e.g. "thinking…"), not part of the answer
    {"t": "usage", "input": int|None, "output": int|None, "model": str|None}
                                    the provider's own report of tokens and the model that answered, once,
                                    at the end; None = not reported (unknown, never 0). Not sent to the UI:
                                    features.py logs it (usage.py) and keeps the model with the answer.
`complete()` collects the deltas into one string.

CLI providers (Claude Code, any custom command) are configured in settings,
including extra command-line arguments, so users can tune speed without
touching code. `preview_command()` shows the exact argv. ChatGPT (Codex models
on the user's ChatGPT plan) signs in with OAuth and lives in `chatgpt.py`.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator

import httpx

from . import catalog
from ..config import secret
from ..i18n import t as tr

Event = dict


@dataclass
class Msg:
    role: str  # "user" | "assistant"
    content: str


class ProviderError(RuntimeError):
    pass


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _input_tokens(u: dict) -> int | None:
    """Anthropic's input_tokens leaves out tokens read from or written to the prompt cache; count them, so input
    means the whole prompt as it does for OpenAI and ChatGPT."""
    base = _int(u.get("input_tokens"))
    if base is None:
        return None
    return base + (_int(u.get("cache_creation_input_tokens")) or 0) + (_int(u.get("cache_read_input_tokens")) or 0)


def usage_event(input: int | None, output: int | None, model: str | None) -> Event:
    return {"t": "usage", "input": _int(input), "output": _int(output), "model": model or None}


LEAN_SYSTEM = ("You are a research-paper reading assistant inside a PDF reader. Answer the user's request "
               "directly in text. Do not edit files or run commands.")


def _flatten(system: str, messages: list[Msg]) -> str:
    parts = [system.strip(), ""]
    if len(messages) == 1:
        parts.append(messages[0].content)
    else:
        for m in messages:
            who = "USER" if m.role == "user" else "ASSISTANT"
            parts.append(f"### {who}\n{m.content}\n")
        parts.append("### ASSISTANT (reply to the last USER message)")
    return "\n".join(parts)


async def _end(proc) -> None:
    """Stop a command and wait for it. On Windows also what it started: a .cmd shim (npm's `claude.cmd`)
    runs the real program as its child, which killing the shim alone would leave running."""
    if proc.returncode is not None:
        return
    if os.name == "nt":
        try:
            tk = await asyncio.create_subprocess_exec("taskkill", "/F", "/T", "/PID", str(proc.pid),
                                                     stdout=asyncio.subprocess.DEVNULL,
                                                     stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(tk.wait(), 10)
        except (OSError, asyncio.TimeoutError):
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(proc.wait(), 10)
    except asyncio.TimeoutError:
        pass


def _split(s: str | None, windows: bool = os.name == "nt") -> list[str]:
    """A command line typed in settings, split the way the user's own shell would: POSIX quoting, or on
    Windows the rules programs use to read their command line (backslashes in paths stay as they are)."""
    try:
        return _split_windows(s or "") if windows else shlex.split(s or "")
    except ValueError as e:
        raise ProviderError(tr("ai.badArgs", error=e))


def _split_windows(s: str) -> list[str]:
    """CommandLineToArgvW: spaces separate outside double quotes; 2n backslashes before a quote are n
    backslashes and the quote toggles quoting, 2n+1 are n backslashes and a literal quote; other
    backslashes are literal."""
    args: list[str] = []
    cur, quoted, started, i = [], False, False, 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            n = len(s) - i - len(s[i:].lstrip("\\"))
            if i + n < len(s) and s[i + n] == '"':
                cur.append("\\" * (n // 2))
                if n % 2:
                    cur.append('"')
                    i += n + 1
                else:
                    i += n
            else:
                cur.append("\\" * n)
                i += n
            started = True
            continue
        if c == '"':
            quoted, started = not quoted, True
        elif c in " \t" and not quoted:
            if started:
                args.append("".join(cur))
            cur, started = [], False
        else:
            cur.append(c)
            started = True
        i += 1
    if quoted:
        raise ValueError("No closing quotation")
    if started:
        args.append("".join(cur))
    return args


class Provider:
    kind = "base"

    def __init__(self, conf: dict):
        self.conf = conf

    async def stream(self, system: str, messages: list[Msg], images: list[bytes] | None = None,
                     max_tokens: int = 4000) -> AsyncIterator[Event]:
        raise NotImplementedError
        yield {}  # pragma: no cover

    def ready(self) -> tuple[bool, str]:
        """Cheap local check for the settings screen: (usable, short Korean note)."""
        return True, ""

    async def complete(self, system, messages, images=None, max_tokens=4000) -> str:
        out = []
        async for ev in self.stream(system, messages, images, max_tokens):
            if ev.get("t") == "delta":
                out.append(ev["text"])
        text = "".join(out).strip()
        if not text:
            raise ProviderError(tr("ai.empty", provider=self.kind))
        return text


# ---------------------------------------------------------------- CLI base
class CLIProvider(Provider):
    timeout = 900

    def build(self, workdir: Path, image_paths: list[str]) -> list[str]:
        raise NotImplementedError

    def ready(self):
        try:
            cmd = self.build(Path("."), [])
        except ProviderError as e:
            return False, str(e)
        if not catalog.find_executable(cmd[0])[0]:
            return False, tr("ai.noCommand", command=cmd[0])
        return True, ""

    def preview_command(self) -> list[str]:
        return self.build(Path(tr("ai.previewTmp")), [tr("ai.previewImage")] if self.conf.get("_preview_images") else [])

    async def _spawn(self, cmd: list[str], cwd: Path):
        exe = catalog.find_executable(cmd[0])[0]  # PATH, then the usual install folders
        if not exe:
            raise ProviderError(tr("ai.commandNotFound", command=cmd[0]))
        return await asyncio.create_subprocess_exec(
            exe, *cmd[1:], cwd=str(cwd), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "NO_COLOR": "1"}, limit=16 * 1024 * 1024)

    async def _lines(self, cmd: list[str], cwd: Path, stdin: str) -> AsyncIterator[str]:
        """Run cmd, feed stdin, yield stdout lines as they arrive. Raises on non-zero exit."""
        proc = await self._spawn(cmd, cwd)
        assert proc.stdin and proc.stdout and proc.stderr

        async def feed():
            try:
                proc.stdin.write(stdin.encode())
                await proc.stdin.drain()
            finally:
                proc.stdin.close()

        feeder = asyncio.create_task(feed())
        err_task = asyncio.create_task(proc.stderr.read())
        try:
            while True:
                line = await asyncio.wait_for(proc.stdout.readline(), self.timeout)
                if not line:
                    break
                yield line.decode(errors="replace").replace("\r\n", "\n")  # Windows programs end lines with CRLF
            await asyncio.wait_for(proc.wait(), 30)
        except asyncio.TimeoutError:
            await _end(proc)
            raise ProviderError(tr("ai.timeout", command=cmd[0]))
        finally:
            await _end(proc)
            await asyncio.gather(feeder, return_exceptions=True)
        self.stderr = (await err_task).decode(errors="replace")
        self.returncode = proc.returncode

    def _run(self, cmd: list[str], cwd: Path, stdin: str):
        """_lines() that always ends the command when the caller stops reading (an error, a cancelled
        request), before the caller removes the command's working folder."""
        return contextlib.aclosing(self._lines(cmd, cwd, stdin))

    def _write_images(self, td: Path, images: list[bytes] | None) -> list[str]:
        paths = []
        for i, img in enumerate(images or []):
            p = td / f"img{i}.png"
            p.write_bytes(img)
            paths.append(str(p))
        return paths


# ---------------------------------------------------------------- Claude Code
class ClaudeCLI(CLIProvider):
    """`claude -p --output-format stream-json --verbose --include-partial-messages`.

    Never saves a session (--no-session-persistence): Snowlit keeps what the AI answered itself, and every
    call runs in a new temporary folder, which would otherwise leave one session per call behind.
    lean=True: replace Claude Code's agent system prompt with a short one, expose no
    tools (only Read when an image is attached) and skip non-explicit MCP servers.
    Uses your normal login (unlike --bare, which needs an API key).
    """
    kind = "claude_cli"

    def build(self, workdir, image_paths):
        c = self.conf
        cmd = spec_command(catalog.SPECS[self.kind], c)
        if c.get("lean"):
            cmd += ["--system-prompt", LEAN_SYSTEM, "--strict-mcp-config",
                    "--tools", "Read" if image_paths else ""]
        elif image_paths:
            cmd += ["--allowedTools", "Read"]
        cmd += _split(c.get("extra_args"))
        return cmd

    async def stream(self, system, messages, images=None, max_tokens=4000):
        with tempfile.TemporaryDirectory(prefix="snowlit-claude-", ignore_cleanup_errors=True) as td:
            td = Path(td)
            paths = self._write_images(td, images)
            prompt = _flatten(system, messages)
            if paths:
                prompt += "\n\nAttached image file(s) — read them before answering:\n" + "\n".join(paths)
            got_any = False
            final = ""
            model, usage = None, None
            async with self._run(self.build(td, paths), td, prompt) as lines:
                async for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    typ = ev.get("type")
                    if typ == "system" and ev.get("model"):
                        model = model or ev["model"]
                    if typ == "stream_event":
                        e = ev.get("event") or {}
                        d = e.get("delta") or {}
                        if e.get("type") == "content_block_delta" and d.get("type") == "text_delta" and d.get("text"):
                            got_any = True
                            yield {"t": "delta", "text": d["text"]}
                        elif e.get("type") == "content_block_start" and (e.get("content_block") or {}).get("type") == "thinking":
                            yield {"t": "status", "text": tr("ai.thinking")}
                    elif typ == "assistant" and not got_any:
                        blocks = (ev.get("message") or {}).get("content") or []
                        final = "".join(b.get("text", "") for b in blocks if b.get("type") == "text") or final
                    elif typ == "result":
                        if isinstance(ev.get("usage"), dict):
                            usage = ev["usage"]
                        mu = ev.get("modelUsage")
                        if isinstance(mu, dict) and mu:  # the model that wrote the most (a small one may help)
                            model = max(mu, key=lambda k: _int((mu[k] or {}).get("outputTokens")) or 0)
                        if ev.get("is_error"):
                            raise ProviderError(tr("ai.claudeError", error=str(ev.get("result") or ev)[:500]))
                        final = ev.get("result") or final
            if usage or model:
                yield usage_event(_input_tokens(usage or {}), (usage or {}).get("output_tokens"), model)
            if not got_any:
                if final.strip():
                    yield {"t": "delta", "text": final.strip()}
                    return
                raise ProviderError(tr("ai.claudeFailed", code=getattr(self, "returncode", "?"),
                                      stderr=(getattr(self, "stderr", "") or "")[-800:]))


# ---------------------------------------------------------------- any CLI described by a spec
def spec_command(spec: "catalog.Spec", conf: dict) -> list[str]:
    """The binary (or the command the user typed), the spec's fixed arguments, then the model and effort flags."""
    cli = spec.cli
    cmd = _split(conf.get("command") or cli.binary) + list(cli.args)
    if conf.get("model") and cli.model_flag:
        cmd += [cli.model_flag, conf["model"]]
    if conf.get("effort") and cli.effort_flag:
        cmd += [cli.effort_flag, conf["effort"]]
    return cmd


class SpecCLI(CLIProvider):
    """A command-line program whose spec (catalog.SPECS) is enough to run it: plain text on stdout.
    Adding such a program to Snowlit is adding its spec."""

    def __init__(self, conf: dict):
        super().__init__(conf)
        self.kind = conf.get("type", "")
        self.spec = catalog.SPECS[self.kind]

    def build(self, workdir, image_paths):
        return spec_command(self.spec, self.conf) + _split(self.conf.get("extra_args"))

    async def stream(self, system, messages, images=None, max_tokens=4000):
        if images:
            yield {"t": "status", "text": tr("ai.noImages")}
        prompt = _flatten(system, messages)
        by_arg = self.spec.cli.prompt == "arg"
        with tempfile.TemporaryDirectory(prefix="snowlit-cli-", ignore_cleanup_errors=True) as td:
            cmd = self.build(Path(td), []) + ([prompt] if by_arg else [])
            got = False
            async with self._run(cmd, Path(td), "" if by_arg else prompt) as lines:
                async for line in lines:
                    got = got or bool(line.strip())
                    yield {"t": "delta", "text": line}
            if getattr(self, "returncode", 0) not in (0, None) and not got:
                raise ProviderError(tr("ai.commandFailed", code=self.returncode, stderr=(self.stderr or "")[-800:]))


# ---------------------------------------------------------------- custom CLI
class CustomCLI(CLIProvider):
    """Any command that reads the prompt on stdin and prints the answer on stdout.
    `command` may contain {model}. Example: `ollama run {model}` or `llm -m {model}`."""
    kind = "custom_cli"

    def build(self, workdir, image_paths):
        tmpl = self.conf.get("command") or ""
        if not tmpl.strip():
            raise ProviderError(tr("ai.customEmpty"))
        return _split(tmpl.replace("{model}", self.conf.get("model") or ""))

    async def stream(self, system, messages, images=None, max_tokens=4000):
        if images:
            yield {"t": "status", "text": tr("ai.noImages")}
        with tempfile.TemporaryDirectory(prefix="snowlit-cli-", ignore_cleanup_errors=True) as td:
            got = False
            async with self._run(self.build(Path(td), []), Path(td), _flatten(system, messages)) as lines:
                async for line in lines:
                    got = got or bool(line.strip())
                    yield {"t": "delta", "text": line}
            if getattr(self, "returncode", 0) not in (0, None) and not got:
                raise ProviderError(tr("ai.commandFailed", code=self.returncode, stderr=(self.stderr or "")[-800:]))


# ---------------------------------------------------------------- HTTP APIs
async def _sse(resp: httpx.Response) -> AsyncIterator[dict]:
    async for line in resp.aiter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            yield json.loads(data)
        except json.JSONDecodeError:
            continue


def _key_status(value: str | None) -> tuple[bool, str]:
    if secret(value) or (value or "").startswith("••••"):
        return True, ""
    if (value or "").startswith("env:"):
        return False, tr("ai.noEnv", name=value[4:])
    return False, tr("ai.noKey")


def _anthropic_usage(u, inp: int | None, out: int | None) -> tuple[int | None, int | None]:
    """A usage object from message_start or message_delta laid over what was seen before (null keeps it)."""
    u = u if isinstance(u, dict) else {}
    i, o = _input_tokens(u), _int(u.get("output_tokens"))
    return (inp if i is None else i), (out if o is None else o)


class AnthropicAPI(Provider):
    kind = "anthropic"

    def ready(self):
        return _key_status(self.conf.get("api_key"))

    async def stream(self, system, messages, images=None, max_tokens=4000):
        key = secret(self.conf.get("api_key"))
        if not key:
            raise ProviderError(tr("ai.anthropicNoKey"))
        msgs: list[dict] = [{"role": m.role, "content": m.content} for m in messages]
        if images:
            blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                   "data": base64.b64encode(b).decode()}} for b in images]
            msgs[-1] = {"role": "user", "content": blocks + [{"type": "text", "text": messages[-1].content}]}
        base = (self.conf.get("base_url") or "https://api.anthropic.com").rstrip("/")
        body = {"model": self.conf.get("model") or "claude-sonnet-5-5", "max_tokens": max_tokens,
                "system": system, "messages": msgs, "stream": True}
        if self.conf.get("effort"):  # sent only when set: the model's own default otherwise
            body["output_config"] = {"effort": self.conf["effort"]}
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=20)) as c:
            async with c.stream("POST", f"{base}/v1/messages", headers=headers, json=body) as r:
                if r.status_code >= 400:
                    raise ProviderError(f"Anthropic API {r.status_code}: {(await r.aread()).decode()[:500]}")
                model, inp, out, cut = None, None, None, False
                async for ev in _sse(r):
                    if ev.get("type") == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                        yield {"t": "delta", "text": ev["delta"]["text"]}
                    elif ev.get("type") == "message_start":  # input tokens and the model come first
                        msg = ev.get("message") or {}
                        model = msg.get("model") or model
                        inp, out = _anthropic_usage(msg.get("usage"), inp, out)
                    elif ev.get("type") == "message_delta":  # the output count so far (cumulative)
                        inp, out = _anthropic_usage(ev.get("usage"), inp, out)
                        cut = cut or (ev.get("delta") or {}).get("stop_reason") == "max_tokens"
                    elif ev.get("type") == "error":
                        raise ProviderError(tr("ai.anthropicError", error=ev.get("error")))
                if cut:  # stopped at max_tokens; internal like "usage": the feature decides if a part is usable
                    yield {"t": "cut"}
                yield usage_event(inp, out, model or body["model"])


def _reports_usage_on_request(base: str) -> bool:
    """Ask for the usage chunk (stream_options.include_usage) only where it is documented: OpenAI and OpenRouter.
    A local or other server may reject a field it doesn't know; it is read when such a server sends usage anyway."""
    host = httpx.URL(base).host
    return host in ("api.openai.com", "openrouter.ai")


class OpenAICompat(Provider):
    """OpenAI, OpenRouter, vLLM, Ollama, LM Studio — anything with /chat/completions."""
    kind = "openai"

    def ready(self):
        base = self.conf.get("base_url") or ""
        if not base:
            return False, tr("ai.noBaseUrl")
        if any(h in base for h in ("localhost", "127.0.0.1", "[::1]")):
            return True, ""
        return _key_status(self.conf.get("api_key"))

    async def stream(self, system, messages, images=None, max_tokens=4000):
        base = (self.conf.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        key = secret(self.conf.get("api_key"))
        headers = {"content-type": "application/json"}
        if key:
            headers["authorization"] = f"Bearer {key}"
        if "openrouter.ai" in base:
            headers["HTTP-Referer"] = "http://localhost/snowlit"
            headers["X-Title"] = "Snowlit"
            if not key:
                raise ProviderError(tr("ai.openrouterNoKey"))
        msgs: list[dict] = [{"role": "system", "content": system}]
        msgs += [{"role": m.role, "content": m.content} for m in messages]
        if images:
            content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(b).decode()}}
                       for b in images]
            msgs[-1] = {"role": "user", "content": content + [{"type": "text", "text": messages[-1].content}]}
        body = {"model": self.conf.get("model"), "messages": msgs, "max_tokens": max_tokens, "stream": True}
        if _reports_usage_on_request(base):
            body["stream_options"] = {"include_usage": True}
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=20)) as c:
            async with c.stream("POST", f"{base}/chat/completions", headers=headers, json=body) as r:
                if r.status_code >= 400:
                    raise ProviderError(f"API {r.status_code}: {(await r.aread()).decode()[:500]}")
                model, inp, out, cut = None, None, None, False
                async for ev in _sse(r):
                    if ev.get("error"):
                        raise ProviderError(tr("ai.apiError", error=ev["error"]))
                    model = ev.get("model") or model
                    u = ev.get("usage")
                    if isinstance(u, dict):  # the last chunk (empty choices) when asked; some servers send it anyway
                        inp = _int(u.get("prompt_tokens")) if _int(u.get("prompt_tokens")) is not None else inp
                        out = _int(u.get("completion_tokens")) if _int(u.get("completion_tokens")) is not None else out
                    for ch in ev.get("choices") or []:
                        t = (ch.get("delta") or {}).get("content")
                        if t:
                            yield {"t": "delta", "text": t}
                        cut = cut or ch.get("finish_reason") == "length"
                if cut:  # stopped at max_tokens; internal like "usage": the feature decides if a part is usable
                    yield {"t": "cut"}
                yield usage_event(inp, out, model or self.conf.get("model"))


class EchoProvider(Provider):
    """Offline test provider: streams the prompt back word by word."""
    kind = "echo"

    async def stream(self, system, messages, images=None, max_tokens=4000):
        if '"highlights"' in system:
            yield {"t": "delta", "text": '{"highlights": []}'}
            return
        yield {"t": "status", "text": tr("ai.thinking")}
        for w in f"[echo] {messages[-1].content[:200]}".split(" "):
            await asyncio.sleep(float(self.conf.get("delay", 0)))
            yield {"t": "delta", "text": w + " "}


TYPES = {"claude_cli": ClaudeCLI, "custom_cli": CustomCLI,
         "anthropic": AnthropicAPI, "openai": OpenAICompat, "echo": EchoProvider}


def make_provider(conf: dict) -> Provider:
    if conf.get("type") == "chatgpt":
        from .chatgpt import ChatGPTPlan  # imports this module; keep the import lazy
        return ChatGPTPlan(conf)
    cls = TYPES.get(conf.get("type", ""))
    s = catalog.spec(conf.get("type", ""))
    if not cls and s and s.cli and s.cli.output == "text":
        cls = SpecCLI
    if not cls:
        raise ProviderError(tr("ai.badType", type=conf.get("type")))
    return cls(conf)


def preview(conf: dict) -> str | None:
    """Shell-quoted command line a CLI provider would run (None for HTTP providers)."""
    p = make_provider(conf)
    if not isinstance(p, CLIProvider):
        return None
    argv = p.preview_command()
    shown = []
    for a in argv:
        if a == LEAN_SYSTEM:
            shown.append(tr("ai.previewSystem"))
        else:
            shown.append(subprocess.list2cmdline([a]) if os.name == "nt" else shlex.quote(a))
    return tr("ai.previewStdin", command=" ".join(shown))

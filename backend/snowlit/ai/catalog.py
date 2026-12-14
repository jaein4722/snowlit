"""The connection catalog: one declarative spec per kind of AI connection.

A spec says how Snowlit talks to that kind: for a command-line program, the binary, how the prompt is delivered,
the model and effort flags, arguments it always gets, a seed list of models (with the effort levels each allows)
and, optionally, a command that lists the installed program's models, whose result is laid over the seed.
API kinds list their models from the service's documented model-list endpoint. Adding a provider means adding
a spec here (plus its labels in the frontend's locale files).

Detection is on demand (Settings opens, or the user presses refresh), never in the background: a program is
looked for on PATH, then in the usual install folders, then at the full path the user typed. Sign-in is read
only from the exit code of a documented status command; without one it is "unknown", never a guess.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from ..config import secret
from ..i18n import t as tr

CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")  # `claude --help`: --effort <level>
ANTHROPIC_EFFORTS = ("low", "medium", "high", "xhigh", "max")  # Messages API output_config.effort
RESPONSES_EFFORTS = ("low", "medium", "high", "xhigh")  # Responses API reasoning.effort; models accept a subset


@dataclass(frozen=True)
class Model:
    id: str
    label: str = ""
    efforts: tuple[str, ...] = ()  # effort levels this model takes; () = no effort setting
    default_effort: str = ""       # "" = not known here (the program or service decides)

    def as_dict(self) -> dict:
        return {"id": self.id, "label": self.label or self.id, "efforts": list(self.efforts),
                "default_effort": self.default_effort}


@dataclass(frozen=True)
class CLI:
    binary: str
    args: tuple[str, ...] = ()          # always passed, right after the binary
    prompt: str = "stdin"               # "stdin", or "arg" (the prompt as the last argument: only for short prompts;
                                        # argument length is limited, and Windows .cmd shims mangle some text)
    model_flag: str | None = None
    effort_flag: str | None = None
    output: str = "text"                # "text": stdout is the answer; other values are parsed by the provider class
    discover: tuple[str, ...] | None = None   # argv after the binary that lists models; parsed by `parse`
    parse: Callable[[str], list[Model]] | None = None
    auth_status: tuple[str, ...] | None = None  # argv after the binary; exit code 0 = signed in
    install_url: str = ""


@dataclass(frozen=True)
class Spec:
    kind: str                     # the connection's "type" in config.json
    cli: CLI | None = None
    seed: tuple[Model, ...] = ()
    models_from: str = ""         # API kinds: "anthropic" | "openai" | "chatgpt" (how the list is fetched)
    effort: bool = False          # the provider sends an effort setting


def _claude_models() -> tuple[Model, ...]:
    # Claude Code's model aliases (`claude --help`: "an alias for the latest model (e.g. 'fable', 'opus', or
    # 'sonnet') or a model's full name"). Its default effort is its own, so none is claimed here.
    return tuple(Model(a, a.capitalize(), CLAUDE_EFFORTS) for a in ("fable", "opus", "sonnet", "haiku"))


SPECS: dict[str, Spec] = {
    "claude_cli": Spec("claude_cli", effort=True, seed=_claude_models(), cli=CLI(
        binary="claude",
        args=("-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
              "--no-session-persistence"),  # Snowlit keeps the record; a call leaves no session behind
        model_flag="--model", effort_flag="--effort", output="claude-stream-json",
        auth_status=("auth", "status"),
        install_url="https://docs.claude.com/en/docs/claude-code/setup")),
    # Any command that reads the prompt on stdin; `command` may contain {model}. Snowlit cannot know whether it
    # keeps sessions of its own.
    "custom_cli": Spec("custom_cli"),
    "anthropic": Spec("anthropic", models_from="anthropic", effort=True, seed=tuple(
        Model(m, efforts=ANTHROPIC_EFFORTS) for m in
        ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"))),
    "openai": Spec("openai", models_from="openai"),  # arbitrary servers: no effort parameter is sent
    "chatgpt": Spec("chatgpt", models_from="chatgpt", effort=True),
    "echo": Spec("echo"),
}

# What "add connection" offers: a name to suggest and the settings it starts from. Labels are in the
# frontend's locale files under ai.template.<name> / ai.template.<name>Desc.
TEMPLATES: list[dict] = [
    {"name": "codex", "conf": {"type": "chatgpt", "model": "", "effort": "medium"}},
    {"name": "claude", "conf": {"type": "claude_cli", "model": "", "effort": "", "command": "claude", "lean": True,
                                "extra_args": ""}},
    {"name": "anthropic", "conf": {"type": "anthropic", "model": "claude-sonnet-5-5", "effort": "",
                                   "api_key": "env:ANTHROPIC_API_KEY", "base_url": "https://api.anthropic.com"}},
    {"name": "openrouter", "conf": {"type": "openai", "model": "typesafe/jev-router", "api_key": "env:OPENROUTER_API_KEY",
                                    "base_url": "https://openrouter.ai/api/v1"}},
    {"name": "local", "conf": {"type": "openai", "model": "", "api_key": "", "base_url": "http://127.0.0.1:11434/v1"}},
    {"name": "openai", "conf": {"type": "openai", "model": "", "api_key": "env:OPENAI_API_KEY",
                                "base_url": "https://api.openai.com/v1"}},
    {"name": "custom", "conf": {"type": "custom_cli", "model": "", "command": ""}},
]


def spec(kind: str) -> Spec | None:
    return SPECS.get(kind or "")


def describe() -> dict:
    """The catalog for the settings screen."""
    kinds = {}
    for k, s in SPECS.items():
        if k == "echo":
            continue
        kinds[k] = {"effort": s.effort, "efforts": sorted({e for m in s.seed for e in m.efforts}, key=_effort_order)
                    or (list(RESPONSES_EFFORTS) if k == "chatgpt" else []),
                    "cli": {"binary": s.cli.binary, "install_url": s.cli.install_url} if s.cli else None}
    return {"kinds": kinds, "templates": TEMPLATES}


def _effort_order(e: str) -> int:
    order = ("minimal", "low", "medium", "high", "xhigh", "max")
    return order.index(e) if e in order else len(order)


# ---------------------------------------------------------------- finding programs
def install_dirs() -> list[Path]:
    """Where installers usually put command-line programs, for an app that started with a short PATH."""
    home = Path.home()
    prefix = os.environ.get("NPM_CONFIG_PREFIX") or os.environ.get("npm_config_prefix")
    if os.name == "nt":
        appdata = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        dirs = [appdata / "npm", home / ".local" / "bin", local / "Programs" / "nodejs",
                Path(os.environ.get("ProgramFiles") or "C:\\Program Files") / "nodejs"]
        if prefix:
            dirs.insert(1, Path(prefix))
        return dirs
    dirs = [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/home/linuxbrew/.linuxbrew/bin"),
            home / ".local" / "bin", home / ".npm-global" / "bin", home / ".volta" / "bin", home / ".bun" / "bin",
            home / "bin"]
    if prefix:
        dirs.insert(4, Path(prefix) / "bin")
    return dirs


def find_executable(command: str) -> tuple[str | None, str]:
    """(full path, how it was found: "path" | "folder" | "typed") or (None, "").

    A full path the user typed is used as it is; a bare name is looked for on PATH, then in install_dirs()."""
    if not command:
        return None, ""
    if os.sep in command or (os.altsep and os.altsep in command) or command.startswith("~"):
        p = os.path.expanduser(command)
        hit = shutil.which(p)
        return (hit, "typed") if hit else (None, "")
    hit = shutil.which(command)
    if hit:
        return hit, "path"
    dirs = os.pathsep.join(str(d) for d in install_dirs() if d.is_dir())
    hit = shutil.which(command, path=dirs) if dirs else None
    return (hit, "folder") if hit else (None, "")


async def _run(argv: list[str], timeout: float) -> tuple[int | None, str]:
    """(exit code, stdout) of a short command; (None, "") when it could not run or took too long."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, env={**os.environ, "NO_COLOR": "1"})
    except OSError:
        return None, ""
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        from .providers import _end
        await _end(proc)
        return None, ""
    return proc.returncode, out.decode(errors="replace")


async def signed_in(s: Spec, exe: str, timeout: float = 10) -> bool | None:
    """Whether the program says it is signed in, by the exit code of its status command; None = unknown.
    Only the exit code is read: the output (account details) is not kept."""
    if not (s.cli and s.cli.auth_status):
        return None
    code, _ = await _run([exe, *s.cli.auth_status], timeout)
    return None if code is None else code == 0


async def detect(providers: dict | None = None) -> list[dict]:
    """Every command-line kind with its program: installed or not, where, signed in (True/False/None).
    A full path typed in a connection of that kind is tried when the usual places have no program."""
    out = []
    for kind, s in SPECS.items():
        if not s.cli:
            continue
        typed = [c.get("command") for c in (providers or {}).values()
                 if isinstance(c, dict) and c.get("type") == kind and c.get("command")]
        exe, found = None, ""
        for cand in [s.cli.binary] + [_first_word(c) for c in typed]:
            exe, found = find_executable(cand)
            if exe:
                break
        out.append({"kind": kind, "binary": s.cli.binary, "installed": bool(exe), "path": exe or "",
                    "found_by": found, "signed_in": await signed_in(s, exe) if exe else None,
                    "install_url": s.cli.install_url})
    return out


def _first_word(command: str) -> str:
    from .providers import _split
    try:
        argv = _split(command)
    except Exception:
        return ""
    return argv[0] if argv else ""


# ---------------------------------------------------------------- model lists
CACHE_SECONDS = 300
CACHE_SIZE = 32
DISCOVER_SECONDS = 10
_cache: OrderedDict[tuple, tuple[float, dict]] = OrderedDict()


def _cached(key: tuple) -> dict | None:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        _cache.move_to_end(key)
        return hit[1]
    _cache.pop(key, None)
    return None


def _remember(key: tuple, value: dict) -> dict:
    _cache[key] = (time.monotonic(), value)
    _cache.move_to_end(key)
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)
    return value


def clear_cache() -> None:
    _cache.clear()


def merge(seed: tuple[Model, ...] | list[Model], found: list[Model]) -> list[Model]:
    """Discovered models laid over the seed: a discovered model keeps what the seed knows about it that discovery
    did not say (label, effort levels), new ones are added, and seed entries discovery did not list stay."""
    by_id = {m.id: m for m in seed}
    out, seen = [], set()
    for m in found:
        base = by_id.get(m.id)
        if base:
            m = Model(m.id, m.label or base.label, m.efforts or base.efforts, m.default_effort or base.default_effort)
        out.append(m)
        seen.add(m.id)
    return out + [m for m in seed if m.id not in seen]


async def discover(s: Spec, exe: str, timeout: float | None = None) -> list[Model] | None:
    """The installed program's own model list, or None (no discovery command, failure, timeout, nothing parsed)."""
    if not (s.cli and s.cli.discover and s.cli.parse):
        return None
    code, out = await _run([exe, *s.cli.discover], timeout or DISCOVER_SECONDS)
    if code != 0:
        return None
    try:
        found = s.cli.parse(out)
    except Exception:
        return None
    return found or None


def _http() -> httpx.AsyncClient:
    """All model-list HTTP goes through here (tests replace it with a MockTransport client)."""
    return httpx.AsyncClient(timeout=httpx.Timeout(20, connect=10))


def _key_id(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16] if value else ""


async def list_models(conf: dict, fresh: bool = False) -> dict:
    """{"models": [...], "source": "seed"|"discovered"|"api"|"none", "error": text or None} for a connection.
    A failed lookup returns the seed (if any) with the error: "couldn't ask" is not "no models". fresh: ask the
    provider again instead of answering from the last few minutes' list (the settings screen's refresh)."""
    s = spec(conf.get("type", ""))
    if not s:
        return {"models": [], "source": "none", "error": None}
    seed = list(s.seed)
    if s.cli:
        exe, _ = find_executable(_first_word(conf.get("command") or "") or s.cli.binary)
        if not exe or not s.cli.discover:
            return _result(seed, "seed" if seed else "none")
        key = (s.kind, exe)
        if not fresh and (hit := _cached(key)) is not None:
            return hit
        found = await discover(s, exe)
        return _remember(key, _result(merge(seed, found), "discovered") if found else _result(seed, "seed"))
    if s.models_from == "chatgpt":
        return await _chatgpt_models()
    if s.models_from in ("anthropic", "openai"):
        key_value = secret(conf.get("api_key"))
        default = "https://api.anthropic.com" if s.models_from == "anthropic" else "https://api.openai.com/v1"
        base = (conf.get("base_url") or default).rstrip("/")
        key = (s.kind, base, _key_id(key_value))
        if not fresh and (hit := _cached(key)) is not None:
            return hit
        try:
            found = await (_anthropic_models if s.models_from == "anthropic" else _openai_models)(base, key_value)
        except Exception as e:  # not cached: the next look asks again
            return _result(seed, "seed" if seed else "none", str(e)[:300])
        return _remember(key, _result(merge(seed, found) if seed else found, "api"))
    return _result(seed, "seed" if seed else "none")


def _result(models: list[Model], source: str, error: str | None = None) -> dict:
    return {"models": [m.as_dict() for m in models], "source": source, "error": error}


async def _anthropic_models(base: str, key: str) -> list[Model]:
    if not key:
        raise RuntimeError(tr("ai.anthropicNoKey"))
    out: list[Model] = []
    after = None
    async with _http() as c:
        for _ in range(10):  # pages of up to 1000; bounded
            params = {"limit": 1000, **({"after_id": after} if after else {})}
            r = await c.get(f"{base}/v1/models", params=params,
                            headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
            if r.status_code != 200:
                raise RuntimeError(f"Anthropic API {r.status_code}: {r.text[:200]}")
            body = r.json()
            for m in body.get("data") or []:
                if not m.get("id"):
                    continue
                eff = ((m.get("capabilities") or {}).get("effort") or {})
                levels = tuple(lv for lv in ANTHROPIC_EFFORTS if (eff.get(lv) or {}).get("supported")) \
                    if eff.get("supported") else ()
                out.append(Model(m["id"], m.get("display_name") or "", levels))
            if not body.get("has_more") or not body.get("last_id"):
                break
            after = body["last_id"]
    return out


async def _openai_models(base: str, key: str) -> list[Model]:
    headers = {"authorization": f"Bearer {key}"} if key else {}
    async with _http() as c:
        r = await c.get(f"{base}/models", headers=headers)
    if r.status_code != 200:
        raise RuntimeError(f"API {r.status_code}: {r.text[:200]}")
    data = r.json().get("data") or []
    return sorted((Model(m["id"], m.get("name") or "") for m in data if isinstance(m, dict) and m.get("id")),
                  key=lambda m: m.id)


async def _chatgpt_models() -> dict:
    from . import chatgpt
    light = Model(chatgpt.LIGHT, efforts=RESPONSES_EFFORTS)
    if not chatgpt.auth().status().get("logged_in"):
        return _result([light], "seed")
    try:
        ms = await chatgpt.auth().models()  # cached by the sign-in itself
    except Exception as e:
        return _result([light], "seed", str(e)[:300])
    return _result([light] + [Model(m["slug"], m.get("display_name") or "", RESPONSES_EFFORTS) for m in ms], "api")

"""Per-machine settings (provider keys, which library folder to use).

Stored outside the library on purpose: API keys never travel through your synced folder. Location:
$SNOWLIT_CONFIG, else the OS's place for app settings (config_dir()). Secrets (API keys, the server token)
are kept in the OS secret store (secret_store.py); config.json holds "store:<name>" in their place.
"""
from __future__ import annotations

import copy
import os
import sys
from pathlib import Path
from typing import Any

from .storage import atomic_write_json, read_json

DEFAULT: dict[str, Any] = {
    "library_dir": "~/SnowlitLibrary",
    "server": {"host": "127.0.0.1", "port": 8765, "token": ""},
    "citekey_pattern": "{auth}{year}{title}",
    "protect_title": True,
    # BibTeX output (docs/CITATION_ENGINE.md §7): preset compact | standard | extended | custom;
    # bib_fields = groups for "custom"; bib_unicode = "latex" (Classic BibTeX accents) | "utf8"
    "bib_preset": "standard",
    "bib_fields": ["pages", "volume", "doi", "series"],
    "bib_unicode": "latex",
    # house style: venue "dblp" | "full" | "short"; authors "first_last" | "last_first" (only names a source split)
    "bib_venue": "dblp",
    "bib_authors": "first_last",
    "bib_arxiv": "none",            # a published paper's arXiv id: "none" | "eprint" | "note"
    # bib.json / identity.json written read-only (a bonus guard; turn off if a sync client cannot update them)
    "bib_readonly_files": True,
    # desktop app: look for a new version at start and once a day (GitHub's latest release), download it,
    # and offer to restart into it. The browser UI ignores it.
    "update_check": True,
    "ui_language": "auto",          # "auto" (the system's/browser's language), "ko" or "en"
    "translate_to": "",            # empty: the UI's language (i18n "lang.name")
    "translate_terms": "natural",   # "natural": translate, English in parentheses once; "english": keep terms in English
    "translate_glossary": [],       # lines: "term" (keep as is) or "term = rendering"
    "answer_language": "",         # empty: the UI's language
    "providers": {
        # ChatGPT sign-in (OAuth); tokens live in auth_dir(), not in this file
        "codex": {"type": "chatgpt", "model": "", "effort": "medium"},
        # small jobs (equation -> LaTeX): the lightest current ChatGPT model, low effort
        "codex-light": {"type": "chatgpt", "model": "@light", "effort": "low"},
        # lean: short system prompt, no tools, no MCP, no saved session -> much faster for reading
        "claude": {"type": "claude_cli", "model": "", "command": "claude", "lean": True, "extra_args": ""},
        "anthropic": {"type": "anthropic", "model": "claude-sonnet-5-5", "api_key": "env:ANTHROPIC_API_KEY",
                      "base_url": "https://api.anthropic.com"},
        # typesafe/jev-router: OpenRouter model that picks a model + effort per request
        "openrouter": {"type": "openai", "model": "typesafe/jev-router",
                       "api_key": "env:OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1"},
        "openai": {"type": "openai", "model": "", "api_key": "env:OPENAI_API_KEY",
                   "base_url": "https://api.openai.com/v1"},
    },
    "features": {
        "summary": "codex", "explain": "codex", "translate": "codex",
        "chat": "codex", "highlights": "codex", "equation": "codex-light",
    },
    # per feature, on top of its connection: {"model": "", "effort": ""}; empty = the connection's own setting
    "feature_models": {},
    "jev": {
        "enabled": False,
        "api_key": "env:OPENROUTER_API_KEY",
        "model": "~typesafe/jev-latest",
        "verify_bib": True,      # ask Jev when a DBLP title match is ambiguous
        "accept_threshold": 0.9,  # P(same paper) needed to auto-accept
        "route_chat": False,     # pick light/strong provider per chat question
        "light": "openrouter",
        "strong": "codex",
    },
    # Decision APIs (ai/decisions.py). api: "" follows the "jev" section above (OpenRouter/Jev, as before 0.3),
    # "off", "openrouter" or "openai"; model "" is the API's default. Keys: each API's own, else an AI connection
    # on the same host, else OPENROUTER_API_KEY / OPENAI_API_KEY. Chat routing keeps jev.light / jev.strong.
    "decisions": {
        # threshold None: jev.accept_threshold. check_every: ask about every match found by title (default: only
        # unclear ones); choose_auto: with several candidates, let the model pick one. Both only with an API set.
        "verify": {"api": "", "model": "", "threshold": None, "check_every": False, "choose_auto": False},
        "route": {"api": "", "model": ""},
        "openrouter": {"api_key": ""},
        "openai": {"api_key": ""},
    },
}


def env(name: str) -> str:
    """SNOWLIT_<name>, or FOLIO_<name> from before the rename."""
    return os.environ.get("SNOWLIT_" + name) or os.environ.get("FOLIO_" + name) or ""


LEGACY_DIR = "~/.config/snowlit"  # every OS up to 0.2 (still the place on Linux)
OLD_DIR = "~/.config/folio"  # the app was called Folio until 0.1.0


def config_dir() -> Path:
    """The OS's place for an app's settings: macOS ~/Library/Application Support/Snowlit, Windows
    %APPDATA%\\Snowlit, Linux $XDG_CONFIG_HOME/snowlit (~/.config/snowlit)."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Snowlit"
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Snowlit"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "snowlit"


def config_path() -> Path:
    if env("CONFIG"):
        return Path(env("CONFIG")).expanduser()
    new = config_dir()
    if not (new / "config.json").exists():
        old = _adopt_old_config(new)
        if old and not (new / "config.json").exists():
            return old / "config.json"  # couldn't copy: keep using the old place
    return new / "config.json"


def _adopt_old_config(new_dir: Path) -> Path | None:
    """First start with the OS's place: copy the settings (and sign-ins) from where an older version kept them,
    ~/.config/snowlit or, before the rename, ~/.config/folio, once. The old folder is never changed."""
    import shutil
    for old in (Path(LEGACY_DIR).expanduser(), Path(OLD_DIR).expanduser()):
        if old == new_dir or not (old / "config.json").exists():
            continue
        try:
            shutil.copytree(old, new_dir, copy_function=shutil.copy2, dirs_exist_ok=True)  # keeps 0600
        except OSError:
            pass
        return old
    return None


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "providers":
            out[k] = _merge(out[k], v)
        elif k == "providers" and isinstance(v, dict) and v:
            out[k] = copy.deepcopy(v)  # the saved provider list is authoritative (lets users delete defaults)
        else:
            out[k] = v
    return out


def auth_dir() -> Path:
    """Per-machine login tokens (ChatGPT OAuth). Next to config.json, never in the library."""
    return config_path().parent / "auth"


def _migrate(cfg: dict) -> dict:
    # v0.1 ran Codex through the `codex` CLI; it now signs in to ChatGPT directly.
    # The CLI's model IDs come from a different catalog, so the model is reset to
    # the account's default; the reasoning effort carries over.
    for conf in (cfg.get("providers") or {}).values():
        if isinstance(conf, dict) and conf.get("type") == "codex_cli":
            effort = conf.get("effort") or "medium"
            conf.clear()
            conf.update({"type": "chatgpt", "model": "", "effort": effort})
        elif isinstance(conf, dict) and conf.get("type") == "claude_cli" and not conf.get("effort"):
            _move_effort(conf)
    return cfg


def _move_effort(conf: dict) -> None:
    """0.2.x had no effort field and suggested `--effort low` in the Claude CLI's extra arguments. Move it into the
    field, so the field, the per-feature effort and the command agree (the command runs as before)."""
    import shlex
    try:
        args = shlex.split(conf.get("extra_args") or "", posix=os.name != "nt")
    except ValueError:
        return
    for i, a in enumerate(args):
        if a == "--effort" and i + 1 < len(args):
            level, rest = args[i + 1], args[:i] + args[i + 2:]
        elif a.startswith("--effort="):
            level, rest = a.split("=", 1)[1], args[:i] + args[i + 1:]
        else:
            continue
        conf["effort"] = level
        conf["extra_args"] = " ".join(rest if os.name == "nt" else (shlex.quote(x) for x in rest))
        return


def load_stored() -> dict:
    saved = read_json(config_path(), {}) or {}
    if _plain_secrets(saved):  # from an older version: move them into the secret store now
        _write(saved)
    saved = _resolve(saved)
    cfg = _migrate(_merge(DEFAULT, saved))
    # A feature the saved settings never assigned gets its default connection; when the saved provider list
    # predates that connection (e.g. "codex-light"), add the default definition so the feature still runs.
    for feature, name in DEFAULT["features"].items():
        if feature not in (saved.get("features") or {}) and name not in cfg["providers"]:
            cfg["providers"][name] = copy.deepcopy(DEFAULT["providers"][name])
    # Before presets existed, bib_fields alone chose the fields. A customised list means "custom".
    if "bib_fields" in saved and "bib_preset" not in saved and saved["bib_fields"] != ["pages", "volume", "doi", "url"]:
        cfg["bib_preset"] = "custom"
    return cfg


def runtime(cfg: dict, library: str = "", token: str = "") -> dict:
    """Overlay launch arguments and environment without changing the stored settings."""
    return {**cfg, "library_dir": library or env("LIBRARY") or cfg["library_dir"],
            "server": {**cfg["server"], "token": token or env("TOKEN") or cfg["server"]["token"]}}


def load() -> dict:
    return runtime(load_stored())


def save(cfg: dict, library: str = "", token: str = "") -> None:
    data = copy.deepcopy(cfg)
    if library or token or env("LIBRARY") or env("TOKEN"):
        # A settings form can send back all displayed fields, including runtime values.
        stored = read_json(config_path(), {}) or {}
        if library or env("LIBRARY"):
            data["library_dir"] = stored.get("library_dir", DEFAULT["library_dir"])
        if token or env("TOKEN"):
            data["server"]["token"] = stored.get("server", {}).get("token", "")
    _write(data)


STORE = "store:"  # config.json's stand-in for a secret kept in the secret store under that name


def _secrets(d: dict, at: tuple = ()):
    """(path, value) of every secret field (SECRET_KEYS) in a settings dict."""
    for k, v in d.items():
        if isinstance(v, dict):
            yield from _secrets(v, at + (k,))
        elif k in SECRET_KEYS and isinstance(v, str):
            yield at + (k,), v


def _plain_secrets(d: dict) -> list:
    return [(p, v) for p, v in _secrets(d) if v and not v.startswith(("env:", STORE))]


def _put(d: dict, path: tuple, value: str) -> None:
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = value


def _write(d: dict) -> None:
    """Write config.json with each secret moved to the secret store, and forget stored secrets no longer used."""
    from . import secret_store
    used = set()
    for path, v in _secrets(d):
        if v.startswith(STORE):
            used.add(v[len(STORE):])
        elif v and not v.startswith("env:"):
            name = "config:" + ".".join(path)
            if secret_store.get(name) != v:  # settings save on every change: write the store only when a secret changed
                secret_store.set(name, v)
            _put(d, path, STORE + name)
            used.add(name)
    before = read_json(config_path(), {}) or {}
    atomic_write_json(config_path(), d)
    for _, v in _secrets(before):
        if v.startswith(STORE) and v[len(STORE):] not in used:
            secret_store.delete(v[len(STORE):])


def _resolve(d: dict) -> dict:
    """The settings with each "store:<name>" replaced by the secret (empty when the store has lost it)."""
    from . import secret_store
    d = copy.deepcopy(d)
    for path, v in _secrets(d):
        if v.startswith(STORE):
            _put(d, path, secret_store.get(v[len(STORE):]) or "")
    return d


def secret(value: str | None) -> str:
    """Resolve 'env:NAME' references."""
    if not value:
        return ""
    if value.startswith("env:"):
        return os.environ.get(value[4:], "")
    return value


SECRET_KEYS = {"api_key", "token"}


def masked(cfg: dict) -> dict:
    def walk(x):
        if isinstance(x, dict):
            return {k: (_mask(v) if k in SECRET_KEYS and isinstance(v, str) else walk(v)) for k, v in x.items()}
        return x
    return walk(cfg)


def _mask(v: str) -> str:
    if not v or v.startswith("env:"):
        return v
    return "••••" + v[-4:] if len(v) > 8 else "••••"


def same_place(a: dict, b: dict) -> bool:
    """Whether two settings of one connection point at the same service (same kind, same address). A stored key
    goes only to the address it was saved for."""
    def addr(c: dict) -> str:
        return (c.get("base_url") or "").strip().rstrip("/")
    return (a.get("type") or "") == (b.get("type") or "") and addr(a) == addr(b)


def fresh_secret(v, stored) -> bool:
    """Whether a secret field in an update is a new one: not masked, and not the saved value (an "env:" reference
    comes back from the screen as it was saved)."""
    return isinstance(v, str) and not v.startswith("••••") and v != stored


def apply_update(cfg: dict, update: dict) -> dict:
    """Merge a settings update from the UI, keeping secrets that come back masked.

    A renamed connection says so: it carries `renamed_from` (the old name, never saved), and keeps the old
    connection's secrets (they are stored again under the new name) unless new ones are typed in. Features and
    chat routing that used the old name follow it.

    A connection whose address or kind changes loses its saved secrets unless new ones come in the same update:
    a stored key goes only to the address it was saved for."""
    renamed: dict = {}

    def providers(old, new):
        old = old if isinstance(old, dict) else {}
        res = {}
        for name, conf in new.items():
            src = old.get(name)
            masked_key = isinstance(conf, dict) and any(
                isinstance(conf.get(k), str) and conf[k].startswith("••••") for k in SECRET_KEYS)
            if isinstance(conf, dict) and "renamed_from" in conf:
                conf = dict(conf)
                frm = conf.pop("renamed_from")
                if name not in old:
                    # the name it had is what the screen last knew; if that was renamed since (an answer still on
                    # its way), a connection with a saved key is the one saved connection this update leaves out
                    gone = [n for n in old if n not in new]
                    was = frm if frm in gone else (gone[0] if len(gone) == 1 and masked_key else None)
                    if was is not None:
                        src = old[was]
                        renamed[was] = renamed[frm] = name
            if src is None and masked_key:
                # a masked key whose connection can't be found: refuse rather than save it without the key
                from .i18n import t as tr
                raise ValueError(tr("settings.unknownConnection", name=name))
            res[name] = walk(src, conf)
            if isinstance(src, dict) and isinstance(res[name], dict) and not same_place(res[name], src):
                for k in SECRET_KEYS:  # moved to another address: a saved key does not go along unless typed again
                    if src.get(k) and not fresh_secret(conf.get(k), src[k]):
                        res[name][k] = ""
        return res

    def walk(old, new):
        if isinstance(new, dict):
            res = dict(old) if isinstance(old, dict) else {}
            for k, v in new.items():
                if k == "providers" and isinstance(v, dict):
                    res[k] = providers((old or {}).get(k) if isinstance(old, dict) else None, v)
                    continue
                if k in SECRET_KEYS and isinstance(v, str) and v.startswith("••••"):
                    continue
                res[k] = walk(res.get(k), v)
            return res
        return new

    res = walk(cfg, update)
    for frm, to in renamed.items():
        for k, v in (res.get("features") or {}).items():
            if v == frm:
                res["features"][k] = to
        jev = res.get("jev") or {}
        for k in ("light", "strong"):
            if jev.get(k) == frm:
                jev[k] = to
    return res

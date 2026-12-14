"""User-facing text: one JSON file per language in snowlit/locales, looked up by key.

Keys are "area.name". Write whole sentences with {name} placeholders; never glue translated pieces
together in code. ko.json is the reference language and the fallback for missing keys. AI prompts
are not UI text and stay in ai/features.py.

The language is per request (the UI sends X-Snowlit-Lang, a browser Accept-Language; server.py sets it),
so one server can answer a Korean and an English window. A message that is kept, such as a failed lookup
stored in bib.json, is stored as its key and values (stored()) and turned into text when shown (shown()),
in the language of whoever reads it.
"""
from __future__ import annotations

import contextvars
import json
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).parent / "locales"
LANGUAGES = ("ko", "en")
_lang: contextvars.ContextVar[str] = contextvars.ContextVar("snowlit_lang", default="ko")


@lru_cache(maxsize=None)
def strings(lang: str = "ko") -> dict[str, str]:
    path = DIR / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def pick(header: str | None) -> str | None:
    """The first supported language in an X-Snowlit-Lang or Accept-Language value ("en-US,en;q=0.9")."""
    for part in (header or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGUAGES:
            return code
    return None


def set_language(lang: str) -> None:
    """The language for the rest of this request (or this program, outside a request)."""
    if lang in LANGUAGES:
        _lang.set(lang)


def current() -> str:
    return _lang.get()


class Text(str):
    """A message in the current language that remembers its key and values, so it can be stored and shown
    again later in another language (stored(), shown())."""
    key: str
    values: dict

    def __new__(cls, key: str, values: dict):
        obj = super().__new__(cls, _render(key, values))
        obj.key, obj.values = key, values
        return obj


class _Keep(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _render(key: str, values: dict) -> str:
    text = strings(current()).get(key) or strings("ko").get(key) or key
    return text.format_map(_Keep({k: shown(v) for k, v in values.items()})) if values else text


def t(key: str, /, **values: object) -> Text:
    """The text for `key` in the current language, with {name} placeholders filled from `values`."""
    return Text(key, values)


def stored(x: object) -> object:
    """A message as JSON that can be shown later in any language: {"k": key, "v": {...}}. Plain text stays text;
    lists keep their items; an exception is stored as its message."""
    if isinstance(x, Text):
        return {"k": x.key, "v": {k: stored(v) for k, v in x.values.items()}}
    if isinstance(x, BaseException):
        if getattr(x, "safe", None) is not None:  # what may be kept (e.g. no response text from a service)
            return stored(x.safe)
        return stored(x.args[0]) if x.args and isinstance(x.args[0], Text) else str(x)
    if isinstance(x, (list, tuple)):
        return [stored(v) for v in x]
    if isinstance(x, (str, int, float)) or x is None:
        return x
    return str(x)


def shown(x: object) -> str:
    """Text for a stored message (or a plain value) in the current language. Lists are joined with "; "."""
    if isinstance(x, dict) and "k" in x:
        return str(t(x["k"], **{k: _back(v) for k, v in (x.get("v") or {}).items()}))
    if isinstance(x, (list, tuple)):
        return "; ".join(shown(v) for v in x if v not in (None, ""))
    if isinstance(x, BaseException):
        return shown(x.args[0]) if x.args else str(x)
    return "" if x is None else str(x)


def _back(v: object) -> object:
    return v if not isinstance(v, (dict, list)) else _Stored(v)


class _Stored:
    """A nested stored message passed as a value; rendered when the outer message is."""
    def __init__(self, v):
        self.v = v

    def __str__(self) -> str:
        return shown(self.v)


MESSAGE_FIELDS = ("lookup_error", "upgrade_error")  # stored messages in a paper's bib


def present(x: object) -> object:
    """A response with every stored message (MESSAGE_FIELDS) shown as text in the current language."""
    if isinstance(x, dict):
        return {k: (shown(v) if k in MESSAGE_FIELDS and v is not None else present(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [present(v) for v in x]
    return x

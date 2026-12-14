"""Token usage log: one line per model call, kept on this machine only (no telemetry; nothing leaves it).

The file is `usage.jsonl` next to config.json (config.config_dir(), never the synced library). A call is

    {"at": 1765400000.0, "feature": "summary", "connection": "codex", "kind": "chatgpt",
     "model": "gpt-5-mini", "effort": "low", "input": 1234, "output": 321, "seconds": 4.2, "ok": true}

Tokens come from the provider's own report; a provider that reports nothing leaves them null (unknown), never 0.
Calls older than the previous month are folded into one line per month, connection, model and feature:

    {"month": "2026-09", "feature": ..., "connection": ..., "kind": ..., "model": ...,
     "calls": 12, "input": 9000, "output": 2000, "unknown": 1, "seconds": 51.0, "cost": 0.0042}

where input/output are the sums of what was reported and `unknown` counts calls with no report. `cost` (US dollars)
is present only when a provider reported one (OpenRouter's Decisions API does); it is the sum of what was reported,
so a group with some unpriced calls shows a lower bound, and a group with none has no cost (unknown, never 0). Folding happens
only on a write, at most once per month per process, after the call's own line is appended; reading totals never rewrites
the file, and never in the background. Several processes may write (the server, `snowlit mcp`, a second server): a fold
holds a lock file next to the log and gives up if the log changed while it worked; appends wait briefly for that lock but
are written even without it. A line this version does not understand (a newer Snowlit's, a hand edit) is kept as it is.
Months are local time.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import config
from .storage import _replace

_lock = threading.Lock()
_folded_for: str | None = None  # the month a write last folded the file in (one check per month per process)
PATH_OVERRIDE: Path | None = None  # tests
LOCK_STALE = 60.0  # seconds: a lock file older than this was left by a process that died mid-fold
APPEND_WAIT = 1.0  # seconds an append waits for a fold in another process before writing anyway
# the fields this version writes; a line with any other field (a newer Snowlit's) is never folded, only kept
_CALL_FIELDS = {"at", "feature", "connection", "kind", "model", "effort", "input", "output", "seconds", "ok", "cost"}
_MONTH_FIELDS = {"month", "feature", "connection", "kind", "model", "calls", "input", "output", "unknown", "seconds",
                 "cost"}


def path() -> Path:
    if PATH_OVERRIDE:
        return PATH_OVERRIDE
    if config.env("CONFIG"):  # a config file named by hand: its folder (keeps tests and portable setups apart)
        return Path(config.env("CONFIG")).expanduser().parent / "usage.jsonl"
    return config.config_dir() / "usage.jsonl"


def _month(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m")


def _prev(month: str) -> str:
    y, m = int(month[:4]), int(month[5:])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _tokens(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _cost(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def record(*, feature: str, connection: str, kind: str, model: str | None, effort: str | None,
           input: int | None, output: int | None, seconds: float, ok: bool = True, now: float | None = None,
           cost: float | None = None) -> None:
    """Append one call. Never raises: a log that can't be written must not fail the feature. `cost` (US dollars)
    is kept only when the provider reported one (OpenRouter's Decisions API does)."""
    global _folded_for
    now = time.time() if now is None else now
    entry = {"at": round(now, 3), "feature": feature or "", "connection": connection or "", "kind": kind or "",
             "model": model or None, "effort": effort or None, "input": _tokens(input), "output": _tokens(output),
             "seconds": round(max(0.0, seconds), 2), "ok": bool(ok)}
    if _cost(cost) is not None:
        entry["cost"] = _cost(cost)
    try:
        with _lock:
            p = path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with _file_lock(p, wait=APPEND_WAIT):  # held or not, the line is written
                with open(p, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - whatever is in the file, the answer must still reach the user
        return
    if _folded_for != _month(now):
        _folded_for = _month(now)  # one try per month: a fold that fails waits for the next month or process
        try:
            fold(now)
        except Exception:  # noqa: BLE001 - the call's line is already written
            pass


def _lock_path(p: Path) -> Path:
    return p.with_name(p.name + ".lock")


@contextmanager
def _file_lock(p: Path, wait: float):
    """A lock between processes: a lock file created exclusively (works on every OS). Yields whether it is held.
    A lock file older than LOCK_STALE is taken over."""
    lk = _lock_path(p)
    held = False
    end = time.monotonic() + wait
    while True:
        try:
            os.close(os.open(lk, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            held = True
            break
        except FileExistsError:
            try:
                if time.time() - lk.stat().st_mtime > LOCK_STALE:
                    lk.unlink(missing_ok=True)
                    continue  # taken over: try to create it again at once
            except FileNotFoundError:
                continue  # released meanwhile
            except OSError:
                pass  # can't check or remove it: wait like for a live lock, never spin
            if time.monotonic() >= end:
                break
            time.sleep(0.05)
        except OSError:
            break
    try:
        yield held
    finally:
        if held:
            try:
                lk.unlink(missing_ok=True)
            except OSError:
                pass


def fold(now: float | None = None) -> bool:
    """Fold calls older than the previous month into monthly lines, if no other process is folding.
    Returns whether the file was rewritten."""
    now = time.time() if now is None else now
    with _lock:
        with _file_lock(path(), wait=0) as held:
            return held and _fold_locked(now)


def _parse(line: str) -> dict | None:
    """The line as a dict if this version understands it, else None (kept as it is, never trusted)."""
    try:
        d = json.loads(line)
    except ValueError:
        return None  # a line cut short by a crash, or not JSON
    return d if isinstance(d, dict) and _sane(d) else None


def _read(p: Path) -> list[dict]:
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [d for d in map(_parse, text.split("\n")) if d is not None]  # not splitlines(): U+2028 may sit in a value


def _sane(d: dict) -> bool:
    """A line as this module writes it (a hand edit or a newer format with other types is skipped, not trusted)."""
    num = (int, float)
    if "month" in d:
        m = d["month"]
        return (isinstance(m, str) and len(m) == 7 and m[4] == "-" and m[:4].isdigit() and m[5:].isdigit()
                and isinstance(d.get("calls", 0), int) and isinstance(d.get("unknown", 0), int))
    if not ("at" in d and isinstance(d["at"], num) and not isinstance(d["at"], bool) and d["at"] > 0):
        return False
    try:
        _month(float(d["at"]))
    except (OverflowError, OSError, ValueError):
        return False
    return True


def _key(d: dict) -> tuple:
    return (d.get("feature") or "", d.get("connection") or "", d.get("kind") or "", d.get("model") or None)


def _fold_locked(now: float) -> bool:
    """Fold calls older than the previous month into monthly lines (the caller holds both locks). Rewrites the file
    only when there is something to fold: a unique temp file, then replace. Lines this version does not understand
    are kept byte for byte. Gives up (returns False) if the file changed while it was read and folded."""
    p = path()
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return False
    text = raw.decode("utf-8", errors="surrogateescape")
    parts = text.split("\n")
    last = parts.pop()  # "" when the file ends with a newline
    texts = [t + "\n" for t in parts] + ([last] if last else [])
    keep_from = _prev(_month(now))
    parsed = [_foldable(_parse(_safe(t))) for t in texts]
    if not any(d is not None and "at" in d and _month(float(d["at"])) < keep_from for d in parsed):
        return False
    groups: dict[tuple, dict] = {}
    rest: list[str] = []
    for t, d in zip(texts, parsed):
        if d is None:
            rest.append(t if t.endswith("\n") else t + "\n")  # not understood: kept as it is
        elif "month" in d:
            k = (d["month"],) + _key(d)
            g = groups.setdefault(k, _empty_fold(d["month"], d))
            _add(g, d.get("calls") or 0, d.get("input"), d.get("output"), d.get("unknown") or 0, d.get("seconds"),
                 d.get("cost"))
        elif _month(float(d["at"])) < keep_from:
            m = _month(float(d["at"]))
            g = groups.setdefault((m,) + _key(d), _empty_fold(m, d))
            known = _tokens(d.get("input")) is not None or _tokens(d.get("output")) is not None
            _add(g, 1, d.get("input"), d.get("output"), 0 if known else 1, d.get("seconds"), d.get("cost"))
        else:
            rest.append(t if t.endswith("\n") else t + "\n")  # a recent call: kept as written
    for g in groups.values():
        if g["cost"] is None:
            del g["cost"]  # no reported cost: leave the field out, as on a call line
    folded = sorted(groups.values(), key=lambda g: (g["month"], g["connection"], g["model"] or "", g["feature"]))
    out = "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in folded) + "".join(rest)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_bytes(out.encode("utf-8", errors="surrogateescape"))
    try:
        if p.stat().st_size != len(raw):  # another process appended without the lock: try again next time
            tmp.unlink(missing_ok=True)
            return False
        _replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return True


def _foldable(d: dict | None) -> dict | None:
    if d is None or not set(d) <= (_MONTH_FIELDS if "month" in d else _CALL_FIELDS):
        return None
    return d


def _safe(t: str) -> str:
    """A line decoded with surrogateescape, for parsing (bytes that are not UTF-8 make it not understood)."""
    try:
        t.encode("utf-8")
        return t
    except UnicodeEncodeError:
        return ""


def _empty_fold(month: str, d: dict) -> dict:
    return {"month": month, "feature": d.get("feature") or "", "connection": d.get("connection") or "",
            "kind": d.get("kind") or "", "model": d.get("model") or None,
            "calls": 0, "input": None, "output": None, "unknown": 0, "seconds": 0.0, "cost": None}


def _plus(a: int | None, b) -> int | None:
    b = _tokens(b)
    if b is None:
        return a
    return b if a is None else a + b


def _add(g: dict, calls: int, inp, out, unknown: int, seconds, cost=None) -> None:
    g["calls"] += int(calls)
    g["input"] = _plus(g["input"], inp)
    g["output"] = _plus(g["output"], out)
    g["unknown"] += int(unknown)
    g["seconds"] = round(g["seconds"] + (float(seconds) if isinstance(seconds, (int, float)) else 0.0), 2)
    c = _cost(cost)
    if c is not None:
        g["cost"] = round((g.get("cost") or 0.0) + c, 8)


def totals(now: float | None = None) -> dict:
    """Totals for this month, last month and all time, each by connection+model and by feature.
    A group's input/output is null when no call in it reported tokens; `unknown` counts such calls.
    `cost` is null when no call in the group reported one."""
    now = time.time() if now is None else now
    rows = _read(path())  # read only: folding is left to writes
    this = _month(now)
    last = _prev(this)
    periods = {"this_month": this, "last_month": last, "all_time": None}
    out: dict = {"months": {"this_month": this, "last_month": last}, "file": str(path())}
    for name, month in periods.items():
        by_model: dict[tuple, dict] = {}
        by_feature: dict[str, dict] = {}
        total = {"calls": 0, "input": None, "output": None, "unknown": 0, "seconds": 0.0, "cost": None}
        for d in rows:
            if "month" in d:
                m, calls, unknown = d["month"], d.get("calls") or 0, d.get("unknown") or 0
            elif "at" in d:
                m, calls = _month(float(d["at"])), 1
                unknown = 0 if (_tokens(d.get("input")) is not None or _tokens(d.get("output")) is not None) else 1
            else:
                continue
            if month and m != month:
                continue
            k = (d.get("connection") or "", d.get("kind") or "", d.get("model") or None)
            g = by_model.setdefault(k, {"connection": k[0], "kind": k[1], "model": k[2],
                                        "calls": 0, "input": None, "output": None, "unknown": 0, "seconds": 0.0,
                                        "cost": None})
            f = by_feature.setdefault(d.get("feature") or "", {"feature": d.get("feature") or "", "calls": 0,
                                      "input": None, "output": None, "unknown": 0, "seconds": 0.0, "cost": None})
            for x in (g, f, total):
                _add(x, calls, d.get("input"), d.get("output"), unknown, d.get("seconds"), d.get("cost"))
        out[name] = {"total": total,
                     "by_model": sorted(by_model.values(), key=lambda g: (-g["calls"], g["connection"], g["model"] or "")),
                     "by_feature": sorted(by_feature.values(), key=lambda g: (-g["calls"], g["feature"]))}
    return out

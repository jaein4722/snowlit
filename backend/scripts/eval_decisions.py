"""Run the Decision API evaluation set (ROADMAP 23) and print false-accept and abstain rates.

Not run by pytest: it calls a paid API. Keys come from environment variables only (OPENROUTER_API_KEY,
OPENAI_API_KEY); Snowlit's settings and secret store are never read.

    python scripts/eval_decisions.py --api openrouter --model ~typesafe/jev-latest
    python scripts/eval_decisions.py --api openai --model gpt-6-luna --record runs/luna.json
    python scripts/eval_decisions.py --replay tests/fixtures/decisions/synthetic_openrouter.json
    python scripts/eval_decisions.py --choices --api openrouter --record runs/jev-choices.json

--choices runs the choice set (choices.json: which of several records is our paper, or none) instead of the
pairs; a pick counts only when the API gave it a probability at or above the threshold.

--record saves every response body, so a run can be replayed offline (and kept as a fixture) later.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from snowlit import i18n  # noqa: E402
from snowlit.ai import decisions  # noqa: E402

PAIRS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "decisions" / "pairs.json"
CHOICES = PAIRS.with_name("choices.json")
QUESTIONS = {"same_work": decisions.same_paper, "published_version": decisions.published_version}


def load_pairs(path: Path = PAIRS) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["pairs"]


async def run_set(pairs: list[dict], u: decisions.Use, questions=tuple(QUESTIONS),
                  client_for=None) -> tuple[dict, dict]:
    """Ask every question about every pair, one call each. -> (probabilities, raw response bodies):
    probs[pair][question] is a probability, or None when it was not answered or could not be asked
    (with the reason in errors)."""
    probs: dict = {}
    raw: dict = {}
    for p in pairs:
        for q in questions:
            seen = []

            async def keep(resp: httpx.Response):
                await resp.aread()
                try:
                    seen.append(resp.json())
                except ValueError:
                    seen.append({"_text": resp.text[:500], "_status": resp.status_code})
            client = client_for(p["id"], q) if client_for else httpx.AsyncClient(timeout=60)
            client.event_hooks["response"].append(keep)
            try:
                probs.setdefault(p["id"], {})[q] = await QUESTIONS[q](u, p["ours"], p["candidate"], client)
            except decisions.DecisionError as e:
                probs.setdefault(p["id"], {})[q] = None
                raw.setdefault("_errors", {}).setdefault(p["id"], {})[q] = str(e)
            finally:
                await client.aclose()
            if seen:
                raw.setdefault(p["id"], {})[q] = seen[-1]
    return probs, raw


def score(pairs: list[dict], probs: dict, threshold: float) -> dict:
    """Per question: accepted = p >= threshold. A false accept is an accepted pair labelled False (the costly
    error: a wrong entry would be taken without review); an abstention is a pair with no probability (refusal,
    missing answer, failed call), which goes to the user like a rejection."""
    out = {}
    for q in {q for v in probs.values() for q in v}:
        rows = [(p["labels"].get(q), probs.get(p["id"], {}).get(q)) for p in pairs if p["labels"].get(q) is not None]
        neg = [pr for lab, pr in rows if lab is False]
        pos = [pr for lab, pr in rows if lab is True]
        fa = sum(1 for pr in neg if pr is not None and pr >= threshold)
        tp = sum(1 for pr in pos if pr is not None and pr >= threshold)
        abst = sum(1 for _, pr in rows if pr is None)
        out[q] = {"pairs": len(rows), "positives": len(pos), "negatives": len(neg),
                  "false_accepts": fa, "true_accepts": tp, "abstains": abst,
                  "false_accept_rate": round(fa / len(neg), 3) if neg else 0.0,
                  "accept_rate_on_positives": round(tp / len(pos), 3) if pos else 0.0,
                  "abstain_rate": round(abst / len(rows), 3) if rows else 0.0}
    return out


def load_choices(path: Path = CHOICES, pairs_path: Path = PAIRS) -> list[dict]:
    """Choice cases with ours and the candidates filled in from the pairs they name."""
    by_id = {p["id"]: p for p in load_pairs(pairs_path)}
    return [{**c, "ours": by_id[c["ours"]]["ours"], "candidates": [by_id[i]["candidate"] for i in c["candidates"]]}
            for c in json.loads(path.read_text(encoding="utf-8"))["cases"]]


async def run_choices(cases: list[dict], u: decisions.Use, client_for=None) -> tuple[dict, dict]:
    """Ask which_record for every case, one call each. -> (picks, raw response bodies): picks[case] is a
    decisions.Pick, or None when it was not answered or could not be asked (with the reason in errors)."""
    picks: dict = {}
    raw: dict = {}
    q = "which_record"
    for c in cases:
        seen = []

        async def keep(resp: httpx.Response):
            await resp.aread()
            try:
                seen.append(resp.json())
            except ValueError:
                seen.append({"_text": resp.text[:500], "_status": resp.status_code})
        client = client_for(c["id"], q) if client_for else httpx.AsyncClient(timeout=60)
        client.event_hooks["response"].append(keep)
        try:
            picks[c["id"]] = await decisions.choose(u, c["ours"], c["candidates"], client)
        except decisions.DecisionError as e:
            picks[c["id"]] = None
            raw.setdefault("_errors", {}).setdefault(c["id"], {})[q] = str(e)
        finally:
            await client.aclose()
        if seen:
            raw.setdefault(c["id"], {})[q] = seen[-1]
    return picks, raw


def score_choices(cases: list[dict], picks: dict, threshold: float) -> dict:
    """A pick is taken when its probability is at or above the threshold (no probability: never taken).
    A false pick is a taken record that isn't our paper (the costly error); "none" and untaken picks leave the list
    to the user."""
    right = wrong = none_right = untaken = abst = no_prob = 0
    for c in cases:
        pk = picks.get(c["id"])
        if pk is None:
            abst += 1
            continue
        if pk.index is not None and pk.probability is None:
            no_prob += 1
        taken = pk.index is not None and pk.probability is not None and pk.probability >= threshold
        if not taken:
            untaken += 1
            none_right += pk.index is None and c["answer"] is None
        elif pk.index == c["answer"]:
            right += 1
        else:
            wrong += 1
    n = len(cases)
    return {"which_record": {"cases": n, "with_answer": sum(1 for c in cases if c["answer"] is not None),
                             "right_picks": right, "false_picks": wrong, "none_when_none": none_right,
                             "left_to_user": untaken, "picks_without_probability": no_prob, "abstains": abst,
                             "false_pick_rate": round(wrong / n, 3) if n else 0.0}}


def replay_clients(recorded: dict):
    """client_for() serving recorded response bodies instead of calling the API."""
    def client_for(pid, q):
        body = recorded["responses"][pid][q]
        return httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=body)))
    return client_for


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", choices=sorted(decisions.ADAPTERS), default="openrouter")
    ap.add_argument("--model", default="")
    ap.add_argument("--threshold", type=float, default=0.9)
    ap.add_argument("--questions", default=",".join(QUESTIONS))
    ap.add_argument("--pairs", type=Path, default=PAIRS)
    ap.add_argument("--record", type=Path, help="save the response bodies here")
    ap.add_argument("--replay", type=Path, help="use saved response bodies instead of calling the API")
    ap.add_argument("--choices", action="store_true", help="run the choice set (which record, or none)")
    a = ap.parse_args(argv)
    i18n.set_language("en")
    pairs = load_pairs(a.pairs)
    questions = tuple(q for q in a.questions.split(",") if q)
    client_for = None
    if a.replay:
        rec = json.loads(a.replay.read_text(encoding="utf-8"))
        a.api, a.model, key = rec.get("api", a.api), a.model or rec.get("model", ""), "replay"
        client_for = replay_clients(rec)
    else:
        key = os.environ.get(decisions.ADAPTERS[a.api].env_key, "")
        if not key:
            print(f"Set {decisions.ADAPTERS[a.api].env_key}.", file=sys.stderr)
            return 2
    u = decisions.Use(a.api, a.model or decisions.ADAPTERS[a.api].default_model, key, a.threshold)
    if a.choices or (a.replay and rec.get("set") == "choices"):
        cases = load_choices(pairs_path=a.pairs)
        picks, raw = asyncio.run(run_choices(cases, u, client_for))
        for c in cases:
            pk = picks[c["id"]]
            got = "-" if pk is None else ("none" if pk.index is None else f"c{pk.index + 1}")
            prob = "-" if pk is None or pk.probability is None else format(pk.probability, ".2f")
            want = "none" if c["answer"] is None else f"c{c['answer'] + 1}"
            print(f"{c['id']:<22} {c['category']:<18} pick={got}({prob}) want={want}")
        result = score_choices(cases, picks, a.threshold)
        return _finish(a, u, raw, result, "choices")
    probs, raw = asyncio.run(run_set(pairs, u, questions, client_for))
    for p in pairs:
        cells = "  ".join(f"{q}={'-' if probs[p['id']].get(q) is None else format(probs[p['id']][q], '.2f')}"
                          f"({'T' if p['labels'].get(q) else 'F'})" for q in questions)
        print(f"{p['id']:<22} {p['category']:<18} {cells}")
    for err_pid, errs in (raw.get("_errors") or {}).items():
        for q, e in errs.items():
            print(f"! {err_pid} {q}: {e}", file=sys.stderr)
    return _finish(a, u, raw, score(pairs, probs, a.threshold), "pairs")


def _finish(a, u: decisions.Use, raw: dict, result: dict, which: str) -> int:
    for err_id, errs in (raw.get("_errors") or {}).items() if which == "choices" else ():
        for q, e in errs.items():
            print(f"! {err_id} {q}: {e}", file=sys.stderr)
    print(json.dumps({"api": u.api, "model": u.model, "threshold": a.threshold, **result}, indent=1))
    if a.record:
        a.record.parent.mkdir(parents=True, exist_ok=True)
        a.record.write_text(json.dumps({"api": u.api, "model": u.model, "set": which,
                                        "responses": {k: v for k, v in raw.items() if k != "_errors"},
                                        "errors": raw.get("_errors", {})}, ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

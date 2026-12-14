"""Jev (TypeSafe) decision model via OpenRouter's Decisions API.

Used for two narrow, typed decisions:
  * same_paper(): is this DBLP/Crossref candidate the same work as ours?  (noul)
  * route():      should a chat question go to the light or strong model?  (choice)

Jev never writes text; it only returns probabilities, so it is cheap and fast.
"""
from __future__ import annotations

import time

import httpx

from .. import usage
from ..config import secret
from ..i18n import t as tr

URL = "https://openrouter.ai/api/alpha/decisions"


class JevError(RuntimeError):
    pass


def _openrouter_key(cfg: dict) -> str:
    """Jev runs on OpenRouter: with no key of its own, use the key of the user's OpenRouter connection."""
    for conf in (cfg.get("providers") or {}).values():
        if isinstance(conf, dict) and "openrouter.ai" in (conf.get("base_url") or ""):
            key = secret(conf.get("api_key"))
            if key:
                return key
    return ""


async def decide(cfg: dict, state, questions: dict, client: httpx.AsyncClient | None = None) -> dict:
    j = cfg.get("jev", {})
    key = secret(j.get("api_key")) or _openrouter_key(cfg)
    if not key:
        raise JevError(tr("jev.noKey"))
    body = {"model": j.get("model") or "~typesafe/jev-latest", "state": state, "questions": questions}
    own = client is None
    client = client or httpx.AsyncClient(timeout=30)
    t0 = time.monotonic()
    try:
        r = await client.post(URL, json=body, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost/snowlit", "X-Title": "Snowlit"})
    finally:
        if own:
            await client.aclose()
    data = r.json() if r.status_code < 400 else {}
    u = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    usage.record(feature="decision", connection="jev", kind="decision", model=body["model"], effort=None,
                 input=u.get("prompt_tokens", u.get("input_tokens")),
                 output=u.get("completion_tokens", u.get("output_tokens")),
                 seconds=time.monotonic() - t0, ok=r.status_code < 400)
    if r.status_code >= 400:
        raise JevError(f"Jev {r.status_code}: {r.text[:300]}")
    return data.get("answers", {})


async def same_paper(cfg: dict, ours: dict, candidate: dict, client=None) -> float:
    """Probability that `candidate` is the same scholarly work as `ours`."""
    ans = await decide(cfg, {
        "our_paper": {k: ours.get(k, "") for k in ("title", "authors", "year", "arxiv_id", "doi")},
        "candidate_record": {k: candidate.get(k, "") for k in ("title", "authors", "year", "venue", "doi")},
    }, {
        "same_work": {
            "type": "noul",
            "instructions": "Decide whether the candidate bibliographic record describes the same work "
                            "as our paper. A conference version and its arXiv preprint count as the same "
                            "work. A journal extension with a different title, a different paper by the "
                            "same authors, or a paper with only a similar title is NOT the same work.",
            "criteria": {
                "true": "Same work: titles match apart from formatting/case, and authors are compatible.",
                "false": "Different work, or the evidence is insufficient to be sure.",
            },
        }
    }, client)
    a = ans.get("same_work", {})
    if a.get("type") == "refusal":
        return 0.0
    return float(a.get("noul", 0.0))


async def route(cfg: dict, question: str, paper_title: str, client=None) -> str:
    ans = await decide(cfg, {"paper": paper_title, "question": question}, {
        "difficulty": {
            "type": "choice",
            "instructions": "Pick which model should answer this question about a research paper.",
            "criteria": {
                "light": "Lookup, definition, rephrasing, or a question answerable from one passage.",
                "strong": "Multi-step reasoning, derivations, critique, comparison with other work, "
                          "or anything needing careful reading of equations or experiments.",
            },
        }
    }, client)
    a = ans.get("difficulty", {})
    return a.get("choice") if a.get("choice") in ("light", "strong") else "strong"

"""Decision APIs: small typed questions answered with a probability or a choice, never with text.

Snowlit asks two kinds of question:
  * bibliography: is this dblp/Crossref candidate the same work as our paper (and, for the published-version
    lookup, is it the published version of our preprint)? Accept/veto only: the answer is a probability that
    the resolver compares with a threshold. It is never written into bibliographic data, and an identifier
    mismatch or a failed code check always wins over it.
  * chat routing: should a question go to the light or the strong connection?

The questions are defined once here, independent of any API. One adapter per API translates them to its
wire format and normalises the answers: a predicate becomes a probability in [0, 1], a choice one of the
offered values. A refusal, a missing answer or an answer of the wrong shape is "not answered" (None), never
a made-up score. A failed call raises DecisionError; callers fall back to manual review (or to the default
chat connection). Nothing here switches to another paid API on its own.

APIs:
  * openrouter: POST https://openrouter.ai/api/alpha/decisions (Jev, Gemini Decision 1 and the other models
    OpenRouter lists under output_modalities=decisions). Questions are an object keyed by name; types noul
    (-> "noul" probability) and choice (-> "choice").
  * openai: POST https://api.openai.com/v1/decisions (gpt-6-luna). Questions are an array; types predicate
    (-> "probability") and choice (`choices: [{value, description}]`); answers come back in question order.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

from .. import usage
from ..config import secret
from ..i18n import t as tr


class DecisionError(RuntimeError):
    """The decision could not be asked (no key, network, HTTP error, unreadable response). The message may quote
    the service's response (for the live answer only); `safe`, when given, is what may be kept in the library:
    API, HTTP status, error class, never response text (i18n.stored uses it)."""

    def __init__(self, message, safe=None):
        super().__init__(message)
        self.safe = safe


def _http_error(name: str, r) -> DecisionError:
    return DecisionError(tr("decisions.httpError", api=name, status=r.status_code, detail=r.text[:300]),
                         safe=tr("decisions.httpStatus", api=name, status=r.status_code))


class NotAnswered(DecisionError):
    """The API answered the call but not the question (refusal, missing or malformed answer)."""


# ---------------- questions (API-neutral) ----------------
@dataclass(frozen=True)
class Question:
    name: str                 # 1-64 ASCII letters, digits, "_" or "-" (accepted by every model)
    kind: str                 # "predicate" (probability that the statement is true) | "choice"
    instructions: str
    true: str = ""            # predicate: what "true" means
    false: str = ""           # predicate: what "false" means
    choices: dict[str, str] = field(default_factory=dict)  # choice: value -> description


SAME_WORK = Question(
    "same_work", "predicate",
    "Decide whether the candidate bibliographic record describes the same work as our paper. A conference "
    "version and its arXiv preprint count as the same work, even when the published title was reworded. A "
    "journal extension with a different title, a different paper by the same authors, or a paper with only a "
    "similar title is NOT the same work.",
    true="Same work: the candidate is our paper (any version of it), and the authors are compatible.",
    false="Different work, or the evidence is insufficient to be sure.")

PUBLISHED_VERSION = Question(
    "published_version", "predicate",
    "Our paper is a preprint. Decide whether the candidate bibliographic record is the formally published "
    "version (conference proceedings or journal) of that same preprint. The published title may be reworded "
    "and authors may be added. A different paper, a follow-up, a journal extension that presents a substantially "
    "new work under a new title, or another preprint is NOT the published version.",
    true="The candidate is the published version of our preprint.",
    false="Not its published version, or the evidence is insufficient to be sure.")

# Several records code found (each with compatible authors) and none it could settle on: which one is our paper?
# The values offered are opaque ("c1", "c2", ... and "none"); code maps them back to its own records, so nothing
# the model returns is ever a key or a field.
NONE_OF_THESE = "none"
MAX_CHOICES = 8


def which_record(n: int) -> Question:
    choices = {f"c{i + 1}": f"Candidate record c{i + 1} describes the same work as our paper." for i in range(n)}
    choices[NONE_OF_THESE] = "None of the candidate records is our paper, or the evidence is insufficient to tell."
    return Question(
        "which_record", "choice",
        "Several bibliographic records were found for our paper. Pick the one that describes the same work as our "
        "paper: the paper itself or its formally published version. A conference version and its arXiv preprint "
        "count as the same work, even when the published title was reworded. A journal extension with a different "
        "title, a different paper by the same authors, or a paper with only a similar title is NOT the same work. "
        "If no candidate is, or you cannot tell, pick none.",
        choices=choices)


ROUTE = Question(
    "difficulty", "choice",
    "Pick which model should answer this question about a research paper.",
    choices={
        "light": "Lookup, definition, rephrasing, or a question answerable from one passage.",
        "strong": "Multi-step reasoning, derivations, critique, comparison with other work, or anything "
                  "needing careful reading of equations or experiments.",
    })


@dataclass
class Answer:
    probability: float | None = None   # predicate: P(true); None = not answered
    choice: str | None = None          # choice: one of the offered values; None = not answered
    probabilities: dict[str, float] = field(default_factory=dict)

    @property
    def answered(self) -> bool:
        return self.probability is not None or self.choice is not None


def _prob(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) and 0.0 <= v <= 1.0 else None


# ---------------- adapters (one per API) ----------------
class Adapter:
    id = ""
    name = ""
    url = ""
    host = ""                 # a connection whose base_url is on this host may lend its key
    env_key = ""              # environment variable read when nothing else gives a key
    default_model = ""
    models: tuple[str, ...] = ()   # a seed list for the settings screen; any model id is accepted

    def body(self, model: str, state: dict, questions: list[Question]) -> dict:
        raise NotImplementedError

    def parse(self, data, questions: list[Question]) -> dict[str, Answer]:
        raise NotImplementedError

    def headers(self, key: str) -> dict:
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


class OpenRouterDecisions(Adapter):
    id = "openrouter"
    name = "OpenRouter Decisions"
    url = "https://openrouter.ai/api/alpha/decisions"
    host = "openrouter.ai"
    env_key = "OPENROUTER_API_KEY"
    default_model = "~typesafe/jev-latest"
    models = ("~typesafe/jev-latest", "google/gemini-decision-1", "cloudflare/clef-flash",
              "inception/mercury-decide", "liquid/d1.2")
    models_url = "https://openrouter.ai/api/v1/models?output_modalities=decisions"

    def headers(self, key):
        return {**super().headers(key), "HTTP-Referer": "http://localhost/snowlit", "X-Title": "Snowlit"}

    def body(self, model, state, questions):
        qs = {}
        for q in questions:
            if q.kind == "predicate":
                qs[q.name] = {"type": "noul", "instructions": q.instructions,
                              "criteria": {"true": q.true, "false": q.false}}
            else:
                qs[q.name] = {"type": "choice", "instructions": q.instructions, "criteria": dict(q.choices)}
        return {"model": model, "state": state, "questions": qs}

    def parse(self, data, questions):
        answers = data.get("answers") if isinstance(data, dict) else None
        if not isinstance(answers, dict):
            raise DecisionError(tr("decisions.badResponse", api=self.name))
        out = {}
        for q in questions:
            a = answers.get(q.name)
            if not isinstance(a, dict):
                out[q.name] = Answer()  # missing or refused ({"type": "refusal"}): not answered
            elif q.kind == "predicate":
                out[q.name] = Answer(probability=_prob(a.get("noul")) if a.get("type") == "noul" else None)
            else:
                c = a.get("choice")
                ok = a.get("type") == "choice" and isinstance(c, str) and c in q.choices
                probs = a.get("probabilities") if isinstance(a.get("probabilities"), dict) else {}
                out[q.name] = Answer(choice=c if ok else None,
                                     probabilities={k: p for k, v in probs.items()
                                                    if (p := _prob(v)) is not None} if ok else {})
        return out


class OpenAIDecisions(Adapter):
    id = "openai"
    name = "OpenAI Decisions"
    url = "https://api.openai.com/v1/decisions"
    host = "api.openai.com"
    env_key = "OPENAI_API_KEY"
    default_model = "gpt-6-luna"
    models = ("gpt-6-luna",)

    def body(self, model, state, questions):
        qs = []
        for q in questions:
            if q.kind == "predicate":
                qs.append({"type": "predicate", "name": q.name,
                           "instructions": f"{q.instructions}\nTrue: {q.true}\nFalse: {q.false}"})
            else:
                qs.append({"type": "choice", "name": q.name, "instructions": q.instructions,
                           "choices": [{"value": v, "description": d} for v, d in q.choices.items()]})
        # input is text (or message items); the facts go in as JSON text
        return {"model": model, "input": json.dumps(state, ensure_ascii=False, indent=1), "questions": qs}

    def parse(self, data, questions):
        answers = data.get("answers") if isinstance(data, dict) else None
        if not isinstance(answers, list):
            raise DecisionError(tr("decisions.badResponse", api=self.name))
        if len(answers) != len(questions):  # answers come in question order; anything else can't be matched
            return {q.name: Answer() for q in questions}
        out = {}
        for q, a in zip(questions, answers):
            if not isinstance(a, dict) or a.get("name") not in (q.name, None):
                out[q.name] = Answer()
            elif q.kind == "predicate":
                out[q.name] = Answer(probability=_prob(a.get("probability")) if a.get("type") == "predicate" else None)
            else:
                c = a.get("choice")
                ok = a.get("type") == "choice" and isinstance(c, str) and c in q.choices
                probs = {}
                for p in (a.get("probabilities") or []) if ok else []:
                    if isinstance(p, dict) and isinstance(p.get("value"), str) and _prob(p.get("probability")) is not None:
                        probs[p["value"]] = _prob(p["probability"])
                out[q.name] = Answer(choice=c if ok else None, probabilities=probs)
        return out


ADAPTERS: dict[str, Adapter] = {a.id: a for a in (OpenRouterDecisions(), OpenAIDecisions())}


async def ask(api: str, key: str, model: str, state: dict, questions: list[Question],
              client: httpx.AsyncClient | None = None, feature: str = "") -> dict[str, Answer]:
    """One call to one API. Raises DecisionError when it could not be asked. Every call that was sent is
    logged in the token usage log (usage.py) under `feature` ("verify" or "route"), whether it worked or not."""
    ad = ADAPTERS.get(api)
    if ad is None:
        raise DecisionError(tr("decisions.unknownApi", api=api))
    if not key:
        raise DecisionError(tr("decisions.noKey", api=ad.name))
    model = model or ad.default_model
    own = client is None
    client = client or httpx.AsyncClient(timeout=30)
    t0, data, ok = time.monotonic(), None, False
    try:
        try:
            r = await client.post(ad.url, json=ad.body(model, state, questions), headers=ad.headers(key))
        except httpx.HTTPError as e:
            raise DecisionError(tr("decisions.connectFailed", api=ad.name, error=type(e).__name__))
        finally:
            if own:
                await client.aclose()
        if r.status_code >= 400:
            raise _http_error(ad.name, r)
        try:
            data = r.json()
        except ValueError:
            raise DecisionError(tr("decisions.badResponse", api=ad.name))
        answers = ad.parse(data, questions)
        ok = True
        return answers
    finally:
        _log_usage(ad, model, feature, data, time.monotonic() - t0, ok)


def _log_usage(ad: Adapter, model: str, feature: str, data, seconds: float, ok: bool) -> None:
    """Decision responses carry `usage` (input/output tokens; OpenRouter also `cost` in US dollars)."""
    u = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
    cost = u.get("cost")
    usage.record(feature=feature, connection=ad.name, kind="decision", model=model, effort=None,
                 input=u.get("input_tokens", u.get("prompt_tokens")),
                 output=u.get("output_tokens", u.get("completion_tokens")), seconds=seconds, ok=ok,
                 cost=cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None)


# ---------------- settings ----------------
# config.json "decisions": {"verify": {"api", "model", "threshold", "check_every", "choose_auto"}, "route": {"api", "model"},
#                           "openrouter": {"api_key"}, "openai": {"api_key"}}
# api "" follows the older "jev" section (OpenRouter with its model); "off" turns the use off.
@dataclass
class Use:
    api: str
    model: str
    key: str
    threshold: float = 0.9
    light: str = ""
    strong: str = ""
    check_every: bool = False   # verify: ask "same work?" about every match found by title, not only unclear ones
    choose_auto: bool = False   # verify: with several candidates, let the model pick one (code checks still apply)

    @property
    def label(self) -> str:
        return f"{ADAPTERS[self.api].name}, {self.model}"


def _host(url: str) -> str:
    try:
        return (urlparse(url or "").hostname or "").lower()
    except ValueError:
        return ""


def key_source(cfg: dict, api: str) -> tuple[str, str]:
    """(key, where it came from) for an API: its own key in the decision settings (for OpenRouter also the
    older jev key), else an AI connection whose base_url is on the API's host, else its environment variable.
    Never a key of another host."""
    ad = ADAPTERS[api]
    d = cfg.get("decisions") or {}

    def where(raw: str, kind: str) -> str:  # "env:NAME" stays an environment variable, not a saved key
        return raw if raw.startswith("env:") else kind
    raw = ((d.get(api) or {}).get("api_key")) or ""
    if secret(raw):
        return secret(raw), where(raw, "own")
    if api == "openrouter":
        raw = (cfg.get("jev") or {}).get("api_key") or ""
        if secret(raw):
            return secret(raw), where(raw, "jev")
    for name, conf in (cfg.get("providers") or {}).items():
        if isinstance(conf, dict) and _host(conf.get("base_url") or "") == ad.host:
            k = secret(conf.get("api_key"))
            if k:
                return k, "connection:" + name
    import os
    k = os.environ.get(ad.env_key, "")
    return (k, "env:" + ad.env_key) if k else ("", "")


def use(cfg: dict, what: str) -> Use | None:
    """Effective settings for "verify" (bibliography) or "route" (chat), or None when that use is off."""
    j = cfg.get("jev") or {}
    s = (cfg.get("decisions") or {}).get(what) or {}
    api = s.get("api") or ""
    if api == "off":
        return None
    if api == "":  # older settings: Jev on OpenRouter, switched by jev.enabled + verify_bib / route_chat
        if not (j.get("enabled") and j.get("verify_bib" if what == "verify" else "route_chat")):
            return None
        api, model = "openrouter", j.get("model") or ""
    else:
        model = s.get("model") or ""
    if api not in ADAPTERS:
        raise DecisionError(tr("decisions.unknownApi", api=api))
    try:
        threshold = float(s.get("threshold") if s.get("threshold") not in (None, "") else j.get("accept_threshold", 0.9))
    except (TypeError, ValueError):
        threshold = 0.9
    return Use(api, model or ADAPTERS[api].default_model, key_source(cfg, api)[0], threshold,
               j.get("light") or "", j.get("strong") or "",
               check_every=s.get("check_every") is True, choose_auto=s.get("choose_auto") is True)


def describe(cfg: dict) -> dict:
    """What the settings screen needs: the APIs, where each would take its key from (never the key), and the
    effective choice per use."""
    def eff(what):
        try:
            u = use(cfg, what)
        except DecisionError:
            u = None
        if u is None:
            return {"api": "off"}
        out = {"api": u.api, "model": u.model}
        out.update({"threshold": u.threshold, "check_every": u.check_every, "choose_auto": u.choose_auto}
                   if what == "verify" else {"light": u.light, "strong": u.strong})
        return out
    return {
        "apis": [{"id": a.id, "name": a.name, "default_model": a.default_model, "models": list(a.models),
                  "key_source": key_source(cfg, a.id)[1]} for a in ADAPTERS.values()],
        "verify": eff("verify"), "route": eff("route"),
    }


async def list_models(cfg: dict, api: str, client: httpx.AsyncClient | None = None) -> list[str]:
    """Decision models an API offers now (OpenRouter's list), else the seed list. Asked only on request."""
    ad = ADAPTERS.get(api)
    if ad is None:
        raise DecisionError(tr("decisions.unknownApi", api=api))
    if not isinstance(ad, OpenRouterDecisions):
        return list(ad.models)
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        r = await client.get(ad.models_url)
    except httpx.HTTPError as e:
        raise DecisionError(tr("decisions.connectFailed", api=ad.name, error=type(e).__name__))
    finally:
        if own:
            await client.aclose()
    if r.status_code >= 400:
        raise _http_error(ad.name, r)
    try:
        data = r.json().get("data") or []
    except (ValueError, AttributeError):
        raise DecisionError(tr("decisions.badResponse", api=ad.name))
    ids = [m.get("id") for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)]
    return ids or list(ad.models)


# ---------------- the questions Snowlit asks ----------------
_OURS = ("title", "authors", "year", "arxiv_id", "doi")
_THEIRS = ("title", "authors", "year", "venue", "type", "doi")


def paper_state(ours: dict, candidate: dict) -> dict:
    """Only public metadata; never the PDF or its text."""
    def pick(d, keys):
        out = {}
        for k in keys:
            v = d.get(k)
            if isinstance(v, list):
                v = ", ".join(str(x) for x in v)
            if v:
                out[k] = str(v)
        return out
    return {"our_paper": pick(ours, _OURS), "candidate_record": pick(candidate, _THEIRS)}


async def _probability(u: Use, q: Question, ours: dict, candidate: dict, client=None) -> float:
    a = (await ask(u.api, u.key, u.model, paper_state(ours, candidate), [q], client, feature="verify")).get(q.name)
    if a is None or a.probability is None:
        raise NotAnswered(tr("decisions.notAnswered", api=ADAPTERS[u.api].name, model=u.model))
    return a.probability


@dataclass
class Pick:
    """The answer to which_record: the index of the chosen candidate (None: none of these) and the probability the
    API gave that choice (None when it gave none: then it can never clear a threshold)."""
    index: int | None
    probability: float | None
    probabilities: dict[int | None, float] = field(default_factory=dict)


def choice_state(ours: dict, candidates: list[dict]) -> dict:
    """Only public metadata; never the PDF or its text."""
    return {"our_paper": paper_state(ours, {})["our_paper"],
            "candidate_records": {f"c{i + 1}": paper_state({}, c)["candidate_record"]
                                  for i, c in enumerate(candidates)}}


async def choose(u: Use, ours: dict, candidates: list[dict], client=None) -> Pick:
    """Which of `candidates` (at most MAX_CHOICES) is our paper, if any. Raises DecisionError (NotAnswered included)
    when there is no answer; the caller leaves the list to the user."""
    candidates = candidates[:MAX_CHOICES]
    if not candidates:
        raise ValueError("choose() needs at least one candidate")
    q = which_record(len(candidates))
    a = (await ask(u.api, u.key, u.model, choice_state(ours, candidates), [q], client, feature="verify")).get(q.name)
    if a is None or a.choice is None:
        raise NotAnswered(tr("decisions.notAnswered", api=ADAPTERS[u.api].name, model=u.model))
    index = lambda v: None if v == NONE_OF_THESE else int(v[1:]) - 1
    return Pick(index(a.choice), a.probabilities.get(a.choice),
                {index(v): p for v, p in a.probabilities.items() if v in q.choices})


async def same_paper(u: Use, ours: dict, candidate: dict, client=None) -> float:
    """P(candidate is the same work as ours). Raises DecisionError (NotAnswered included) when there is none."""
    return await _probability(u, SAME_WORK, ours, candidate, client)


async def published_version(u: Use, ours: dict, candidate: dict, client=None) -> float:
    """P(candidate is the published version of our preprint). For the published-version lookup."""
    return await _probability(u, PUBLISHED_VERSION, ours, candidate, client)


async def route(u: Use, question: str, paper_title: str, client=None) -> str:
    """"light" or "strong". Not answered -> "strong" (the safe side); a failed call raises."""
    a = (await ask(u.api, u.key, u.model, {"paper": paper_title, "question": question}, [ROUTE], client,
                   feature="route")).get(ROUTE.name)
    return a.choice if a is not None and a.choice in ("light", "strong") else "strong"

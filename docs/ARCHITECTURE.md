# Architecture

```
 Chrome extension ──┐                        ┌── dblp SPARQL / Crossref / arXiv  (bibliography, no AI)
                    ▼                        │
 Browser UI (React + PDF.js) ──HTTP/NDJSON──▶ FastAPI (backend/snowlit) ──┼── AI providers: ChatGPT plan (OAuth →
                                             │                         │   api.openai.com Responses), claude CLI,
                                             │                         │   Anthropic, OpenAI-compatible, custom CLI
                                             ▼                         └── OpenRouter Decisions API (Jev, optional)
                                   Library folder (JSON + PDF)
                                   config folder (per machine; OS place, config.config_dir()): config.json,
                                     usage.jsonl (token usage log, usage.py)
                                   OS secret store: API keys, server token, ChatGPT sign-in (secret_store.py)
```

The desktop app (`desktop/`) shows the same browser UI in the OS webview and starts the server for it
(see "Desktop app" below).

## Library on disk

```
<library>/
  folders.json                         {"folders": [{id, name, parent}]}
  papers/<pid>/meta.json               paper record (below) without bibliographic data
  papers/<pid>/bib.json                the entry: record, rendered raw, status, pinned key, history (0444)
  papers/<pid>/identity.json           arXiv id, DOI, dblp key, pinned key (0444)
  papers/<pid>/paper.pdf
  papers/<pid>/annotations.json        user highlights + notes
  papers/<pid>/text.json               extracted page text (derived, rebuildable)
  papers/<pid>/ai/summary3.json        cached AI outputs
  papers/<pid>/ai/summary.json
  papers/<pid>/ai/highlights.json
  papers/<pid>/ai/translate_blocks.json  paragraph translations per page (by paragraph id)
  papers/<pid>/ai/translation_notes.json selection translations kept as notes
  papers/<pid>/ai/explanations.json      selection/region explanations (quote or page rectangle, answer, connection, model)
  papers/<pid>/translation.md          the whole paper translated, plain Markdown (written on "Translate all")
  papers/<pid>/ai/chats.json
```

`bib.json` and `identity.json` are written only by `bib/bib_store.py` (docs/BIB_GUARDRAILS.md);
`Library.get()` merges them into the shape below and `save_meta()` never writes those fields.
The first start after the split moves old libraries over once, backing up each meta.json to
`<library>/backups/layout-v2-<time>/`. Format 3 (0.3.0) brings bib.json / identity.json to version 3, backing
up the files it changes (trash included) to `<library>/backups/bib-v3-<time>/`. A library (or a bib.json) newer than this
Snowlit knows opens read-only (`GET /api/health` says why; writes answer 409).

`meta.json` as the API returns it:

```jsonc
{
  "id": "p_…", "title": "…", "authors": ["…"], "year": "2025", "venue": "…",
  "abstract": "…", "arxiv_id": "2408.00714", "doi": "…", "url": "…",
  "folders": ["f_…"], "tags": [], "has_pdf": true, "added_at": 0, "updated_at": 0,
  "bib": {
    "raw": "@inproceedings{ravi2024sam, …}",   // rendered from `record` (or pasted, status manual)
    "record": { "type": "inproceedings", "title": "…", "authors": ["…"], "booktitle": "…", "pages": "…",
                "year": "…", "doi": "…", "url": "…", "dblp_key": "conf/…", "source": "dblp|crossref|arxiv" },
    "generated": true,
    "alternates": [{ "key": "journals/…", "title": "…", "venue": "…", "year": "…" }],  // other published versions
    "lookup_error": null,                       // why a source could not be asked (not "not found")
    "key": "ravi2024sam",                      // pinned once assigned
    "status": "dblp|doi|arxiv|manual|unresolved",
    "is_preprint": false,
    "source_url": "https://dblp.org/rec/…",
    "checked_at": 0,
    "candidate": null,                          // grey-zone DBLP hit awaiting user review
    "published": {                              // bib.json v3: is there a published version? (preprints)
      "status": "confirmed|candidate|not_found|failed", "stage": "vor|accepted|", "checked_at": 0,
      "target": { "dblp_key": "conf/…", "doi": "…", "title": "…", "venue": "…", "year": "…" },
      "sources": [{ "source": "dblp|arxiv|crossref", "answer": "found|none|failed", "at": 0, "kind": "…" }]
    },
    "history": [{ "raw": "…", "status": "dblp", "source_url": "…", "replaced_at": 0 }],
    "key_history": [{ "from": "…", "to": "…", "at": 0 }]
  }
}
```

Title/authors/year/venue are derived from `bib.raw` whenever a record is applied.

## Bibliography pipeline (`service.py`, `bib/`)

1. **Identify**: arXiv id / DOI from the import string, or sniff page 1 of the PDF
   (largest font in the top half → title; arXiv stamp; first DOI).
2. **Resolve** (`Resolver.resolve`): dblp through its SPARQL service (`bib/dblp.py`; dblp.org's search API and
   `.bib` pages answer programs with an anti-bot page): by DOI, then by title with the text index (all words;
   if nothing scores ≥ 0.93, a looser prefix search on distinctive words). Best non-CoRR hit with title
   similarity ≥ 0.93 → record (type, title, ordered authors without homonym numbers, proceedings title or
   journal/volume/issue, pages, DOI, publisher, primary page); same-score versions: conference first, the rest
   kept as `alternates`. Else Crossref metadata for the DOI. Else the dblp CoRR record. Else the arXiv API
   (`@misc` with eprint). Each source failure becomes a note (`lookup_error`), never "not found".
   `bib/render.py` renders the record by preset (`bib_preset`: compact | standard | extended | custom with
   `bib_fields`; `bib_unicode`: latex | utf8). Changing them re-renders all generated entries, keys unchanged;
   `GET /api/papers/{pid}/bib.txt?preset=` renders another preset without saving (the toolbar copy button).
   Same-title hits must agree on authors (same first author, ≥ half of the shorter list in common). 0.75–0.93 matches become `candidate`
   (optionally checked by the decision API; accepted only above `accept_threshold`).
3. **Apply** (`apply_bib`): validate required fields per entry type → `protect_title` → pin/assign key
   (`make_key` pattern, de-duplicated with b/c/… suffixes) → derive display fields → push the old record
   to `history`.
4. **Published version** (`Resolver.published_version`, docs/CITATION_ENGINE.md): for preprints, dblp
   (`find_published`), arXiv (the authors' DOI, `journal_ref`, an "accepted" comment) and Crossref relations
   (`has-preprint`, `is-preprint-of`) are asked; DOIs are checked against their Crossref records. The answer
   (confirmed / candidate / not found / lookup failed, with each source's answer and time) goes to
   `bib.published` through `bib_store.record_published`; a check in which a source failed never replaces a
   stronger earlier answer. The user switches (`POST /api/papers/{pid}/bib/accept-published`).
5. **Export**: concatenate `bib.raw` of papers in a folder (optionally with subfolders), sorted by key.

## AI layer (`ai/`)

- `providers.py`: `Provider.stream(system, messages, images) -> async iterator` of
  `{"t":"delta"|"status"}`. CLI providers spawn a process per request, write the prompt to stdin and parse
  stdout:
  - Claude: `claude -p --output-format stream-json --verbose --include-partial-messages --no-session-persistence
    [--model] [--effort] [lean flags] [extra]`. A call never leaves a session behind (each runs in a new temporary
    folder). `lean` = short `--system-prompt`, `--tools ""` (or `Read` with images), `--strict-mcp-config`.
    (`--bare` is not used: it ignores OAuth logins.)
  - Custom: any command (`{model}` substituted) that reads stdin and prints the answer.
  - Anthropic / OpenAI-compatible: HTTP SSE streaming. Anthropic gets `output_config.effort` when one is set;
    OpenAI-compatible servers get no effort parameter.
- `catalog.py`: one spec per connection kind (binary, fixed arguments, prompt on stdin or as an argument, model
  and effort flags, a seed model list with effort levels per model, an optional discovery command and parser,
  a sign-in status command, an install link) and the templates "add connection" offers. A plain-text CLI needs
  only a spec (`SpecCLI`). Programs are found on PATH, then in the usual install folders, then at a typed full
  path; sign-in is the status command's exit code or unknown. Model lists: discovery laid over the seed (seed on
  failure or timeout), Anthropic `GET /v1/models` (effort levels from `capabilities.effort`), OpenAI-compatible
  `GET /models`, the ChatGPT sign-in's own list; kept in memory for 5 minutes, at most 32 lists. Detection and
  lists run only when Settings asks (opening, refresh), never in the background.
- `features.py`: a job carries its feature; `provider_conf()` lays `feature_models[feature]` (model, effort; empty =
  the connection's) over the connection, unless Jev routed a chat to another connection.
- `chatgpt.py`: ChatGPT plan usage via Sign in with ChatGPT, as documented for open-source / locally run apps
  (developers.openai.com/siwc/token-sharing-open-source). No CLI binary.
  - Sign-in: authorize at `auth.openai.com/api/accounts/authorize` with `client_id=dynamic_agent_client`,
    `agent_name_hint=Snowlit` and a persistent `ext_agent_host_id` (`urn:uuid:…`) on first registration; the
    callback returns the issued `client_id` (`oaiapp_…`), reused for later sign-ins (`id_token_hint`,
    `login_hint`). PKCE S256 + `state` + `nonce`; scopes `openid profile email offline_access resource.invoke
    chatgpt.tokens.use.direct`; `resource=https://api.openai.com/v1`.
  - Callback: a temporary listener on `127.0.0.1:1455` (another free port if busy) serves `/auth/callback`.
    When the browser is on another machine, the user pastes the failed callback URL (`/api/auth/chatgpt/complete`).
    `state` is single-use and expires after 10 minutes.
  - Tokens: code exchange and refresh at `auth.openai.com/api/accounts/oauth/token` (form, no secret). ID token
    checked against the JWKS (RS256 per discovery; signature, `iss`, `aud` = issued client ID, `exp`, `nonce`;
    10 s clock-skew leeway). Plan usage requires `chatgpt.tokens.use.direct` in the granted scopes. Access tokens
    last 1 h and are refreshed 5 min early (not before `earliest_refresh_at`; a failed early refresh keeps using
    the still-valid token) under a lock; the rotated refresh token is saved before use. Terminal refresh errors (`invalid_grant`, …) clear the
    tokens but keep the registration; network errors and 5xx keep everything. Sign-out revokes the refresh token
    (`revocation_endpoint` from discovery).
  - Inference: `POST api.openai.com/v1/responses` with `store:false`, `stream:true`, `instructions` = system
    prompt, full history in `input`, images as `input_image` data URLs, optional `reasoning.effort`; no
    `max_output_tokens`/`temperature` (rejected on this route). Only `response.completed` counts as success;
    `response.failed`/`incomplete`/`error` and cut streams raise. One retry after a 401 with a forced refresh.
    Usage-limit and eligibility codes (`subscription_sharing_*`) map to Korean messages with the usage link.
  - Models: `GET api.openai.com/v1/models` → `models[]` with `visibility == "list"`; an empty `model` setting
    uses the first one.
- `features.py`: `job_*` builders return a `Job` (provider name, system, messages, images, finish callback,
  lock key). `run_job` returns the finished result; `stream_job` yields events then `done`. Finish callbacks
  write caches (`ai/*.json`) or append chat turns. Paper context = page-tagged text (`[p.N]`), capped at
  ~180k chars.
- `decisions.py`: Decision APIs. The questions (`same_work`, `published_version`, `difficulty`) are defined
  once; an adapter per API translates them: OpenRouter `POST /api/alpha/decisions` (questions keyed by name,
  `noul`/`choice`, any model it lists under `output_modalities=decisions`) and OpenAI `POST /v1/decisions`
  (a `questions` array, `predicate`/`choice`, `gpt-6-luna`). Answers become a probability or a choice; a
  refusal, a missing or malformed answer is "not answered" and raises `NotAnswered`, so the resolver leaves the
  match to the user without a score. Settings: `decisions.verify` / `decisions.route` (`api` "" follows the
  older `jev` section, "off", "openrouter", "openai"); keys from `decisions.<api>.api_key`, then (OpenRouter)
  `jev.api_key`, then an AI connection on the same host, then the API's environment variable. Never another
  API's key, and never another API after a failure. The resolver gets two hooks from `service.make_resolver`: `verify` ("same work", grey-zone dblp hits) and
  `verify_published` ("is the published version of": grey-zone hits in the published-version check, and a DOI
  candidate whose record passed the title/first-author check). A hit whose authors disagree is never asked; the
  answer is kept as `jev_p` / `verified_by` and as published-version evidence (source `decision`, kind `verified`). Nothing is
  asked when our paper has no author list (the author check can't be made) or when the authors' own DOI on arXiv
  names another work. Live (2026-12-11, OpenRouter, 16 labelled pairs, threshold 0.9): Jev and Gemini Decision 1
  made no false accept; on "published version" Jev accepted 5 of 6 true pairs and Gemini Decision 1 4 of 6, and
  Jev's 0.89 for a journal extension shows why code checks gate every accept (docs/LIVE_CHECKS.md). The OpenAI
  adapter follows OpenAI's documentation but has not been run live yet. `scripts/eval_decisions.py` runs the labelled pairs in
  `tests/fixtures/decisions/` live and prints false-accept and abstain rates; `--choices` runs the choice set
  (`choices.json`: which of several records is our paper, or none). Live (2026-12-11, OpenRouter, 8 cases, 0.9):
  Jev and Gemini Decision 1 gave a probability with every pick, 5/5 right, 0 false picks; both picked the
  Dropout journal paper for its arXiv report below the threshold (0.70, 0.83).
- `review.py` (backend root): the decision API over a finished lookup, used only when a Decision API is set for
  verification and only from interactive lookups (`resolve_bib`: the BibTeX panel, importing a paper; never the
  bulk .bib import, the published-version check or reference lookups). From `Resolver.considered` /
  `Resolved.match` it makes one state per paper, `bib.review` in meta.json (lookup state, not bibliographic data):
  `check` (code settled on one record found by title), `choose` (several records, or the only one not taken),
  `doubted`, `confirmed`, `kept`, `picked`, `settled_by_id` (the paper's own DOI or arXiv id, every source
  answering: never asked), `unavailable` (a source failed and the entry is a fallback or none: couldn't ask, with
  `lookup_error`, never shown as settled). It keeps
  the paper's own metadata at lookup time (`ours`), what the model compares with. `decisions.choose()` asks
  `which_record`, a choice over opaque values `c1`…`cN` and `none` that code maps back to dblp keys; only records
  whose authors agree are offered, and a pick is taken only at or above the threshold (no probability: never) and
  after `_agrees` on its record, fetched within the lookup's dblp budget. The user's actions (check, keep, let the
  model decide, use, revert) are endpoints that change entries only through `bib_store` from records fetched again.
  A record the user chose is pinned (`bib_store.pinned`: bib.json `match.found_by` is `user` or `published_check`;
  Keep as is sets it through `bib_store.pin_choice`, keeping code's way as `code_found_by`). `resolve_bib` then
  skips the decision layer and keeps the record (refreshed when the lookup lands on it again); a different find is
  added to the list (`review.offer_newer`, `bib.review.newer`). `POST /bib/resolve?fresh=true` drops the pin.

## HTTP API

```
GET     /api/health                           PUT/GET /api/settings (secrets masked)
GET/POST /api/folders     PATCH/DELETE /api/folders/{fid}
GET     /api/papers?folder=&q=&unfiled=       GET/PATCH/DELETE /api/papers/{pid}
GET/POST /api/papers/{pid}/pdf
POST    /api/import {query, folder}           POST /api/import/upload (multipart)
POST    /api/papers/{pid}/bib/resolve         PUT /api/papers/{pid}/bib {raw, use_raw_key}
PUT     /api/papers/{pid}/bib/key {key}       POST /api/papers/{pid}/bib/check-upgrade
POST    /api/papers/{pid}/bib/accept-dblp {key}
POST    /api/papers/{pid}/bib/accept-published
POST    /api/bib/check-upgrades               GET /api/export.bib?folder=&include_sub=
GET/PUT /api/papers/{pid}/annotations
GET     /api/papers/{pid}/ai                  cached summary3 / summary / highlights / translation notes
POST    /api/papers/{pid}/ai/{kind}           non-streaming (summary3|summary|highlights|explain|translate)
POST    /api/papers/{pid}/stream/{kind}       NDJSON (summary3|summary|explain|translate|translate-note|translate-blocks)
GET     /api/papers/{pid}/blocks/{page}       paragraphs with boxes (code) and their translation if cached
GET     /api/papers/{pid}/translation         pages translated / total / translation.md
POST    /api/papers/{pid}/translation/export  write translation.md      DELETE /api/papers/{pid}/translation-notes/{id}
GET/POST /api/papers/{pid}/chats              DELETE /api/papers/{pid}/chats/{cid}
POST    /api/papers/{pid}/chats/{cid}         non-streaming chat turn
POST    /api/papers/{pid}/chats/{cid}/stream  NDJSON chat turn
GET     /api/decisions                        Decision APIs, key source per API (never the key), effective choices
GET     /api/decisions/models?api=            decision models the API lists now (OpenRouter), else the known ones
POST    /api/papers/{pid}/bib/review/check | keep | decide | revert   the match check / the candidate list (review.py)
POST    /api/papers/{pid}/bib/review/use      take a listed record {key}
POST    /api/providers/preview                exact command line for a (possibly unsaved) CLI provider
GET     /api/papers/{pid}/references          the paper's bibliography (from its PDF, cached)
POST    /api/papers/{pid}/references/{i}/lookup | add   resolve one entry / add it to the library
GET     /api/papers/{pid}/equations           display-equation regions per page (from the PDF's fonts, cached)
GET     /api/papers/{pid}/text?pages=2-5&max_chars=  extracted text by page, capped (agents, `snowlit mcp`)
POST    /api/papers/{pid}/ai/equation {image, page, rect}  region -> LaTeX (cached per region)
POST    /api/providers/status {providers}     readiness per provider (CLI on PATH, key present, ChatGPT signed in)
GET     /api/auth/chatgpt                     sign-in status (+ pending sign-in)
POST    /api/auth/chatgpt/login {new_account, consent}   start sign-in → auth_url
POST    /api/auth/chatgpt/complete {redirect_url}        finish from a pasted callback URL
POST    /api/auth/chatgpt/cancel | logout | ack          GET /api/auth/chatgpt/models
POST    /api/providers/test                   tiny prompt; returns time to first token and total
```

Auth: if `server.token` is set, every `/api/*` call needs `x-snowlit-token` (or `?token=` for PDF URLs).
Without a token only localhost Host headers are served (blocks LAN access and DNS rebinding).
CORS allows localhost origins and browser-extension origins.

## MCP server (`mcp_server.py`)

`snowlit mcp` is an MCP server on stdio for AI agents. It is a thin client of the running Snowlit server over
HTTP (that process owns the library, the per-paper locks and the AI sign-ins) and refuses with a clear
message when the server is down. Tools: search_papers, list_folders, get_paper, import_paper, read_text,
get_bibtex, export_bibtex, resolve_bibliography, list_references, lookup_reference, add_reference,
get_ai_results, summarize, generate_highlights, ask_paper (takes and returns chat_id), paper_card
(`templates/paper_card.md`; cached parts only unless generate=true). No tool edits bibliographic data,
deletes, or touches settings and sign-in; `tests/test_mcp.py` pins the tool list. The SDK is the optional
extra `snowlit[mcp]`.

## Frontend

- `api.ts`: fetch wrapper (server URL + token in localStorage), `stream()` NDJSON reader.
- `Library.tsx`: folder tree (drag papers/folders), import box, upload/drop, search, `.bib` export.
- `Reader.tsx`: PDF + side panel (요약 (summary) / 질문 (Q&A) / 하이라이트 (highlights) / 번역 (translation) / 서지·폴더 (bibliography/folder)), selection popover,
  region capture, streaming cards.
- `PdfView.tsx`: internal links go through `onItemClick` (link target -> page + position): a target in the
  bibliography opens a citation card (`Citation.tsx`), others scroll to the exact spot; printed `[n]`
  without a link is read from the text layer; hovering a link previews its target (bibliography text, or a
  crop of the page; figure captions show the figure above them); outline panel; a page anchor keeps the
  reader's page through layout changes (restored position, zoom); hovering a detected display equation shows
  an fx button that renders the region from the PDF at high resolution. `Equation.tsx`: region -> LaTeX.
- `PdfView.tsx` (rendering): lazy page rendering; highlights mapped onto pdf.js text items by squashed-text matching
  (`computeRanges`) and drawn through `customTextRenderer`.
- `BibPanel.tsx`: status badges, candidate/upgrade cards, raw BibTeX, edit, key rename, history.
- `Settings.tsx`: the settings dialog shell (section sidebar, search, save on change: one PUT per change with only
  the changed keys, text fields on blur/Enter, Esc restores). `settings/ui.tsx`: the row, fold and segmented
  control every section uses; `settings/sections.tsx`: general, library, reading, BibTeX, extension, server
  connection. `AISettings.tsx`: AI connections (ChatGPT account block, provider rows with readiness badges, add-
  connection picker, command-line programs), AI per feature, token usage; `DecisionSettings.tsx`: the Decision API.

## Extension

MV3. The action, context menu and shortcut use the same service worker import path. Only the two local
HTTP hosts are granted at install. `access.js` validates addresses and requests an individual HTTPS host on
a user gesture. arXiv links and DOIs go to `/api/import`. Direct PDFs are fetched with browser credentials
and uploaded without site cookies. Requests reject redirects. The server and folder are local preferences.
The extension keeps a server-bound token in `chrome.storage.session` and opens `#/paper/<id>` without it.
The web reader handles its own login. See [Chrome Web Store](CHROME_WEB_STORE.md).

## Desktop app (`desktop/`)

Tauri 2: a small Rust program that opens the OS webview (WKWebView, WebView2, WebKitGTK), so no browser is
bundled. The app is the server. Other clients (browser tabs, the extension) keep talking to the same server.

```
Snowlit.app ── spawns, holds stdin ──▶ snowlit-server (PyInstaller one-folder build of backend/snowlit)
   │  window: http://127.0.0.1:<port>/       └─ first stdout line: {"event": "starting"|"running"|"busy"|"error", ...}
   └─ polls GET /api/health until it answers, then navigates the window there
```

- `backend/snowlit/desktop.py` (`python -m snowlit.desktop`) is the server's desktop mode. It reads the normal
  config, so the app never parses config files or localized text. It reports the outcome as one JSON line:
  - `running`: a Snowlit server already answers on the port. The app uses it and leaves it running on quit.
  - `busy`: another program holds the port. The splash page explains, with the config path.
  - `starting`: this process serves (uvicorn).
- A server the app started stops when its stdin reaches end of file. The app holds the pipe, so a quit, a
  crash or a force-quit all end the server. On a normal quit the app closes the pipe, waits up to 5 s, then
  kills. Waiting on the pipe is a blocking read, so it costs no CPU. uvicorn's own loop also polls, ten
  times a second, to see whether it should stop. Desktop mode replaces that loop with an asyncio event set by
  the pipe or a signal, so an idle server sleeps (measured 0.00 % CPU; numbers in LIVE_CHECKS.md).
- `--login-path` (macOS/Linux): apps opened from Finder get a bare PATH. The server takes PATH from the
  user's login shell so CLI providers (`claude`, custom commands) are found.
- When a token is configured, it is passed to the window as `?token=`. The desktop UI stores it in localStorage.
- `desktop/ui/` is the splash and error page, with strings in `desktop/ui/locales/<lang>.json`. The app calls
  `snowlitShow(key, vars, detail)` through webview eval. No page gets IPC: the remote UI has no Tauri
  capabilities.
- `src-tauri/src/main.rs` handles what a browser would otherwise do:
  - `target="_blank"`, `window.open` and links leaving the server origin open in the default browser.
    The ChatGPT sign-in (a blank popup, then `window.open(url)`) works this way on macOS.
  - Downloads (the `.bib` export) go to the Downloads folder and are shown in Finder/Explorer.
  - The window's own file-drop handler is off, so the page's PDF drop zone works.
- Building: `scripts/build_sidecar.py` makes a clean venv (`desktop/.venv`, runtime dependencies only) and
  runs PyInstaller (`sidecar/snowlit-server.spec`) into `desktop/out/sidecar/`. `tauri build` copies that
  folder into the bundle. On macOS this goes through `bundle.macOS.files` (`tauri.macos.conf.json`), which
  keeps PyInstaller's symlinks; `bundle.resources` would copy each linked library twice (98 MB instead of
  142 MB). It lands in `Contents/Resources/snowlit-server/`.
- macOS target: Apple silicon, macOS 14 and later.
  - `LSMinimumSystemVersion`, plus `MACOSX_DEPLOYMENT_TARGET` in `src-tauri/.cargo/config.toml`.
  - The server must be built with a Python made for older macOS (python.org, or python-build-standalone via
    uv); Homebrew's targets the Mac it was built on.
  - `scripts/macho.py` checks the arm64 minimum macOS of every native file. The release script and CI fail on
    any file above 14.0.
- Signing (`scripts/build_macos.py`): Tauri signs only the app's executable and the bundle seal, without
  `--deep`, so the server's native files are signed before bundling (`scripts/sign_macos.py`).
  - Order: libraries first, the executable last.
  - Developer ID, hardened runtime, secure timestamp.
  - `src-tauri/entitlements/sidecar.plist` is empty: the server ran under the hardened runtime without
    exceptions (start-up, PDF parsing, TLS). A local ad-hoc test adds `disable-library-validation`, because
    ad-hoc signatures have no Team ID.
  - Notarization (`--notarize`) uses a `notarytool` keychain profile saved by the owner; no credentials live in
    the repository.

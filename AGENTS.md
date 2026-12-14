# Snowlit (snowlit)

Instructions for anyone — people and coding agents — working on this repository.

A local AI paper reader for researchers who write in LaTeX (AI/computer vision first, other fields welcome).
Two goals, in priority order:

1. **Exact, consistent BibTeX.** Bibliographic data comes from authoritative sources (dblp, Crossref, arXiv)
   and every entry is rendered by code in one house style.
2. **Reading help.** 3-line summary, detailed summary, Q&A over the whole paper, explain/translate a
   selection, AI highlights, region (figure/table/equation) capture. All backed by the user's own AI
   (ChatGPT plan via Sign in with ChatGPT, Claude Code CLI, Anthropic API, OpenAI-compatible incl.
   OpenRouter, custom CLI).

The UI is in Korean and English (Settings → Language; "auto" follows the system). Code, comments, commit messages
and developer docs are in English.

## Principles

These decide trade-offs. When a feature conflicts with one, change the feature.

1. **A lightweight local program.** Avoid anything that loads the user's computer. Prefer light options
   (e.g. OS webview over a bundled browser), do work on demand rather than in the background, near-zero CPU
   when idle, bounded caches and concurrency, lazy PDF rendering, no big indexes or databases. Heavy compute
   goes to the user's chosen AI; bundled heavy models (OCR, embeddings, local LLMs) are not shipped by default.
   An inherently heavy feature is opt-in and says so.
2. **Easy to learn, hard to master.** Someone who knows nothing uses it at once, with no onboarding effort:
   layout and interactions follow the paper-reader conventions users already know (Moonlight in particular),
   with Snowlit's own brand. Power users can change almost everything through settings (AI per feature, prompts,
   BibTeX presets/fields, shortcuts, behaviour). Good zero-config defaults; basic settings up front, advanced
   ones folded away; customizations survive updates and can be reset.
3. **Easy to contribute to.** It is open source. One obvious place per concern (providers, features/prompts,
   bib sources, storage, locales); one-command dev setup; tests that run offline. User-facing strings live in
   per-language translation files, never hard-coded (Korean included) — keep the mechanism small (a `t()`
   helper + JSON). See "User-facing text" under Conventions for where each locale file lives.
4. **Local-first and private.** Papers, notes and manuscripts stay on the user's machine. Only the user's chosen
   AI and the bibliographic sources receive data. No telemetry by default.
5. **Transparent, swappable AI.** Always show which connection/model answers each feature. No lock-in to one
   provider, and nothing in between may silently change models, effort or context.
6. **Facts verified by code; AI assists.** Bibliographic data comes from authoritative sources without LLMs
   (see Invariants). AI answers carry evidence: page citations, anchoring to the source text.
7. **Graceful failure.** The extension, AI, network or sync failing must not break the core. Say why, and keep
   "couldn't ask" distinct from "not found".
8. **Portable data.** Plain files (JSON, PDF, BibTeX) and easy export; leaving Snowlit never traps data.
9. **Respect others' work.** Never solve or evade bot checks; never take other services' code, prompts or
   branding.
10. **Cross-platform.** macOS, Windows and Linux, including the packaged app. Don't rely on one OS's behaviour
    (file permissions, paths, shells); use OS conventions for config/secret storage.
11. **Written as if public.** The repository may become public at any time: no secrets, personal data, local
    absolute paths or machine-specific config in commits; check licenses of anything vendored or ported.

## Development strategy

This repository follows GitHub Flow. If `AGENTS.local.md` exists in the root of the main checkout (the first
path in `git worktree list`), read it as well: it holds maintainer-only notes and is never committed.

- `main` is the release-ready default branch. Never force-push it. Changes reach it through pull requests,
  except release commits (versions and the CHANGELOG section), documentation-only commits and commits that
  change only the website (`site/`), which may be pushed to `main` directly once the owner approves that push:
  a tag runs the full tests before publishing, and a push that changes `site/` redeploys the website.
- Each change gets a short-lived, descriptive branch from the latest `origin/main`: `feat/<topic>` for
  user-facing features, `fix/<topic>` for bug fixes, `chore/<topic>` for tooling, build or cleanup work,
  `docs/<topic>` for documentation only. Keep unrelated work on separate branches. No long-lived `develop`,
  `release/*` or `hotfix/*` branches; urgent fixes use the same branch-and-pull-request flow.
- Work that runs in parallel (several people or agent sessions) uses one worktree per branch:
  `git worktree add .worktrees/<topic> -b feat/<topic> origin/main` (add `.worktrees/` to
  `.git/info/exclude`). Never switch branches in a checkout someone else is working in, and keep the main
  checkout clean on `main`.
- Delete a branch (and its worktree) once its pull request is merged. GitHub deletes the remote branch on merge;
  remove the local branch and worktree yourself. `main` is protected from force pushes and deletion.

### Commits

- Commit often on your branch; local commits need no separate approval. One topic per commit; squash noisy
  intermediate commits before merging when practical.
- Commits that the owner or the owner's agents make here are authored by the repository owner; outside
  contributors commit under their own name (CONTRIBUTING.md). **Never add AI attribution** — no `Co-Authored-By` lines
  for an AI, no "Generated with …" footers, no agent session links — to commits, PR titles or PR bodies.
- Commit messages: one short subject line in the imperative ("Add trash for deleted papers"). Add a body
  of a line or two only when the reason is not obvious from the change; never a bullet list of what changed
  (the diff shows that).

### Push and pull request approval

When a change on its branch is finished, push the branch and open a pull request without waiting to be asked;
what matters is a carefully written description (see "Pull requests"). Pushing more commits to your own open pull
request, rewriting its description or force-pushing its branch with `--force-with-lease` needs no approval either.
Merging is the owner's call: the owner checks each pull request and merges it. Never merge a pull request, push
to `main` or push a tag without explicit approval for that action. Instructions to work on a change, follow this
workflow or prepare a release are not approval to merge.

### Pull requests

Write pull requests in English and target `main`. One topic per pull request, small enough to review in one
sitting; split a branch that grows into several. Pull requests are squash-merged, so the title becomes the commit
subject on `main`: imperative, sentence case, with no type prefix or trailing period, e.g.
`Add BibTeX house styles and field corrections`.

```markdown
One or two sentences on what changes and why.

- Main change and its user-visible effect.
- Other notable change or behavior.

Tested with:

- `python -m pytest -q` - N passed.
- `npm run build` - `backend/snowlit/web` rebuilt and committed.
- Live: what was run against the real services or in the app (and a row in docs/LIVE_CHECKS.md).

Closes #N.
```

- List only checks that were actually run, with their results. Say what could not be tested here (a release
  path that needs a dry run, a service without a key, another OS).
- When the owner should look at something before merging (a screen, a live check, a wording), end with a
  `To check:` line saying what and how.
- Size the description to the change: a documentation, website or CI-only pull request may be one sentence and
  its check; code changes use the whole template.
- Say in the first sentence when a pull request builds on another one (`Builds on #N.`) or must wait for
  something (a release, a merge).
- Include `Closes #N` only when the pull request fully resolves that issue.
- No `Title`, `Body` or changed-file sections: the pull request and its diff already show them.
- Answer review by pushing new commits to the branch; rebase on `origin/main` when it conflicts.

### Day-to-day workflow

1. Check the current branch and working tree; preserve any uncommitted work, yours or anyone else's.
2. `git fetch origin`, then create a branch (in its own worktree if another branch has work in progress)
   from `origin/main`.
3. Commit focused changes on that branch. When the change is finished, push it and open a pull request; the
   owner reviews and merges it.
4. Before opening the pull request, run the local checks for what changed: `cd backend && python -m pytest -q`
   for the backend; `npm run build`, with the rebuilt `backend/snowlit/web` committed, after a change in
   `frontend/src`; `node --test tests/extension.test.mjs` for the extension. Documentation and the website need
   none, but open a changed page in a browser. Update `README.md` / `CHANGELOG.md` when user-facing behavior or
   setup changed, and run a new user-facing feature live once (docs/LIVE_CHECKS.md).
5. Before merging: the pull request checks pass and the owner has reviewed it.

### Repository safety

Never commit `dist/`, `build/`, `.worktrees/`, `.env` or `.env.*`, `AGENTS.local.md` or other `*.local.md`
notes, signing certificates or keys, API keys or tokens, or anything from a real library or config folder
(papers, the config folder or the secret store). Use made-up names in docs and tests unless they are public examples.

## Layout

```
backend/snowlit/
  server.py          FastAPI app: REST + NDJSON streaming endpoints, auth guard, serves the built UI
  service.py         import (arXiv/DOI/PDF URL/upload), BibTeX resolve/apply, citation-key policy, export
  references.py      the open paper's bibliography read from its PDF (no network) + entry title/author guesses
  equations.py       display-equation regions from the PDF's math fonts (no AI): rows, figures/tables skipped
  mcp_server.py      `snowlit mcp`: MCP server (stdio) for agents, a thin client of the running server's HTTP API;
                     no bib-editing/delete/settings tools; card template in templates/paper_card.md
  desktop.py         `python -m snowlit.desktop`: the desktop app's server mode (one JSON status line on stdout,
                     reuse/busy detection, stops on stdin EOF, login-shell PATH, no idle polling)
  netfetch.py        PDF download from a user-typed URL: public addresses only (every redirect), size cap
  storage.py         file-based library (one directory per paper; syncs via Drive/Dropbox)
  usage.py           token usage log: one JSONL line per model call in the config folder (never the library),
                     old months folded into monthly totals when writing; totals for Settings and MCP
  bib/bib_store.py   the only writer of bib.json / identity.json (typed inputs, read-only files, migration)
  bib/bib_import.py  a user's .bib read losslessly (@string, crossref) and matched to the library; .tex cite keys
  ai/guard.py        Layer 0: refuse requests to change bibliographic data before any model call
  config.py          per-machine settings outside the library, in the OS's place (config_dir(); copied once from
                     ~/.config/snowlit); secret fields saved as "store:<name>"
  secret_store.py    API keys, server token, ChatGPT sign-in in the OS secret store (keyring), secrets.json fallback
  i18n.py            t(key, **values) over locales/<lang>.json (imported as `tr`), per request (X-Snowlit-Lang);
                     stored()/shown() for messages kept in the library; locales/ko.json, en.json
  pdftext.py         PyMuPDF text extraction, paragraph boxes per page, first-page title/arXiv/DOI sniffing
  bib/bibtex.py      lossless BibTeX parse, set_key, protect_title, make_key
  bib/resolver.py    dblp (SPARQL) -> Crossref (DOI) -> dblp CoRR -> arXiv; optional verifier hook
  bib/dblp.py        dblp SPARQL client (search, by-DOI, record + ordered authors); SourceUnavailable
  bib/render.py      structured record -> Classic BibTeX; presets compact/standard/extended/custom,
                     spec field order, Unicode -> BibTeX accents (rules: docs/CITATION_ENGINE.md)
  ai/providers.py    provider interface: stream() events; Claude/custom CLIs, Anthropic, OpenAI-compat
  ai/chatgpt.py      Sign in with ChatGPT (OAuth + PKCE, 127.0.0.1 callback, refresh) + Responses API provider
  ai/features.py     Job builders for each reading feature; run_job / stream_job
  ai/decisions.py    Decision APIs (OpenRouter, OpenAI): API-neutral questions (same work, published version,
                     route), one adapter per API; verifier hook for grey-zone matches, chat routing
  review.py          the decision API over a lookup's result: one match checked ("same paper?") or a candidate
                     list ("which one?"); one review state per paper (meta.json bib.review) for panel and list
  web/               BUILT frontend (committed so `pip install` works without Node)
backend/tests/       pytest; network mocked with httpx.MockTransport; fake claude executable; mocked OpenAI auth
frontend/src/        React + react-pdf (PDF.js). Library.tsx, Reader.tsx, PdfView.tsx (pages, links, fx buttons),
                     BibPanel.tsx, BibImport.tsx (.bib import), Citation.tsx (citation card), Equation.tsx (LaTeX dialog), Settings.tsx
                     (settings shell; sections in settings/), AISettings.tsx, Markdown.tsx, clipboard.ts, api.ts
extension/           Chrome MV3 extension (optional): import current page/link into Snowlit
desktop/             desktop app (Tauri 2, OS webview): src-tauri/ (Rust shell: starts/stops the server, links,
                     downloads), ui/ (splash and error page + locales), sidecar/ + scripts/ (PyInstaller server)
site/                the website (GitHub Pages, deployed by pages.yml on a push to main): en at the root, ko/,
                     plain HTML/CSS/JS with no build step and nothing loaded from other sites
docs/                ARCHITECTURE.md, ROADMAP.md, LIVE_CHECKS.md (what was run live), DESIGN.md (look and layout), CITATION_ENGINE.md (BibTeX spec), STORAGE_SYNC.md (sync decision),
                     OVERLEAF_COMPANION.md (idea), MOONLIGHT_PARITY.md (feature gap table)
```

## Commands

```bash
cd backend && pip install -e ".[dev]"      # once
cd backend && python -m pytest -q          # must stay green
cd frontend && npm install && npm run build  # type-checks, then writes backend/snowlit/web
cd frontend && npm run dev                 # UI on :5173, proxies /api to :8765
snowlit --port 8765                          # run (see README for --library, --token, --host)
cd desktop && npm install && npm run sidecar && npm run build  # desktop app (needs Rust); `npm run dev` to try
```

After changing anything in `frontend/src`, run `npm run build` so `backend/snowlit/web` is up to date
before committing (the built assets are part of the repo).

Tests (`.github/workflows/ci.yml`) run on pull requests, by hand, and before every release, not on
pushes to `main`: pytest on Ubuntu (Python 3.10 and 3.15), macOS and Windows (3.15); `npm ci && npm run build`
must leave `backend/snowlit/web` unchanged (the build is deterministic with the lockfile); the desktop app is
packaged on macOS, Windows and Linux, installed, and run (`desktop/scripts/smoke_app.py`: the server starts,
imports and reads a paper, and ends with the app; screenshots are kept as artifacts); the versions in `backend/pyproject.toml`, `frontend/package.json`,
`extension/manifest.json`, `desktop/package.json`, `desktop/src-tauri/tauri.conf.json` and
`desktop/src-tauri/Cargo.toml` must agree. A pull request runs only the jobs its files can affect (the
`changes` job; table in docs/DEVELOPMENT.md): documentation and `site/` run only the version check, and a change
to `ci.yml` or `.github/actions/` runs everything. By hand or from a release, every job runs.
A tag is a release, cut from `main` by the maintainer: bump those six versions, add a
`## <version> - <YYYY-MM-DD>` section to `CHANGELOG.md`, push a `v<version>` tag; `release.yml` runs the tests,
builds the wheel/sdist, the extension zip and the desktop apps (once: those same files are installed and run, and the
tests skip their own app build; macOS signed and notarized; update files signed
with the updater key; `latest.json` for the app's updater; `SHA256SUMS`), and publishes a GitHub release
marked Latest (never a pre-release, even below 1.0: `releases/latest` skips pre-releases). App and extension files have fixed names, so `releases/latest/download/<file>` links
stay valid. Running `release.yml` by hand is a dry run (files as an artifact, nothing published). Before a
release, run `update-test.yml` by hand (an old build updating to a new one; Linux in CI, Windows installers
for a real PC). The signing secrets are listed at the top of `release.yml`; losing the updater key means
installed apps can't be updated. Tag and push only when the owner asks.

## Invariants — do not break these

- **BibTeX is rendered from authoritative records, by code.** A record is structured fields fetched from
  dblp (SPARQL), Crossref (DOI) or arXiv; `render.render()` turns it into BibTeX in one house style, and the
  record is stored next to the text (`bib.record`). Never hand-edit fields from other sources (summaries,
  chat, AI output) into a record. A manually pasted entry (`status: manual`) is stored as pasted and never
  re-rendered. Display fields (title/authors/venue/year) are derived from the stored entry.
- **"Couldn't ask" is not "not found".** A source that fails (network, non-200, non-JSON, dblp.org's
  anti-bot page) raises `SourceUnavailable`; record why in `bib.lookup_error` / `bib.upgrade_error` and fall
  through to the next source. Never solve or evade bot checks (dblp.org pages, OpenReview); use dblp's SPARQL
  service, which dblp offers for programs.
- **No LLM in the bibliographic path.** Identification, lookup, parsing and export are deterministic code.
  The only AI allowed is an *optional, default-off* decision API used as a veto/accept signal for an
  already-found candidate. Its output must never be written into bibliographic data, and it can never
  override an identifier mismatch or a failed code check. Summaries or chat must never feed into bib data.
- **Citation keys are pinned.** Once a paper has a key it survives re-resolve, upgrade to the published
  version and manual paste (unless the user ticks "use pasted key"). Keys change only via `rename_key()`.
  Replaced records go to `bib.history`.
- **Auto-accept only on a strong match.** DBLP title similarity >= 0.93; the grey zone (0.75–0.93) is
  left as `bib.candidate` for the user (or the optional verifier).
- **Library files are plain JSON + PDF (plus the optional `translation.md`), one directory per paper**, written atomically. Don't introduce a
  database file into the library folder (breaks Drive/Dropbox sync). Sync is left to the user's own sync
  tool (docs/STORAGE_SYNC.md); all library file access goes through `storage.py`.
- **One writer for bibliographic data** (docs/BIB_GUARDRAILS.md). `papers/<pid>/bib.json` and
  `identity.json` are written only by `bib/bib_store.py`, from typed inputs (`Resolved` from the resolver,
  `UserPaste` from the request handler, a `PublishedCheck` from the resolver, an `ImportedEntry` read from the
  user's `.bib`, a key rename, identifiers found by code). `save_meta()` drops those
  fields and `meta.json` alone is never trusted for them; `tests/test_bib_store.py` scans for other writers.
- **Per-machine settings and secrets stay out of the library folder** (they would sync and mix between
  machines) and are masked in `GET /api/settings`. Their home is the per-machine config location and, for
  secrets, the OS secret store where one exists (principle 10): `config.config_dir()` (macOS Application Support,
  Windows %APPDATA%, Linux XDG) and `secret_store.py`. An older `~/.config/snowlit` is copied once and never
  changed; secrets never go into config.json (it holds `store:<name>`). Tests use the file fallback (conftest).
- Without a token the server answers only for localhost Host headers; with `--host` other than
  localhost a token is mandatory.
- AI highlights are kept only if the sentence is found in the extracted text (`_anchor`).
- **ChatGPT plan usage only through the documented flow.** Sign in with ChatGPT (dynamic client
  registration, `auth.openai.com/api/accounts/*`) and the public `api.openai.com/v1/responses`. Never reuse
  the Codex CLI's OAuth client ID, never call `chatgpt.com/backend-api`, and don't shell out to `codex`.
  Tokens are kept apart from `config.json` and never in the library (the secret store, under `chatgpt`).

## Conventions

- BibTeX output rules live in `docs/CITATION_ENGINE.md` (owner's spec + status notes at the top). Follow an
  existing standard where there is one (arXiv export form, BibTeX accent commands); otherwise define a Snowlit
  rule and write it down there. Golden-output tests in `tests/test_bib_sources.py` pin every preset.
- Code adapted from a colleague's private project carries exactly the comment
  `# Adapted from a colleague's private project (used with permission).` — logic only, never copied code,
  and never that project's name. Permission was given by the colleague (docs/ROADMAP.md).
- Every new backend behavior gets a pytest test. Use fixtures/mocks for dblp SPARQL, Crossref, arXiv,
  OpenRouter; never hit the network in tests. CLI providers are tested with fake executables
  (see `tests/test_streaming.py`).
- Streaming protocol: NDJSON lines `{"t":"status"|"delta","text":...}`, ending in `{"t":"done","result":...}`
  or `{"t":"error","message":...}`. Errors are reported in-band (HTTP 200).
- Providers: implement `stream()`; `complete()` is derived. CLI providers implement `build()` so the
  settings screen can preview the exact command.
- Keep prompts in `ai/features.py` (`job_*` functions) until they move to editable files (see ROADMAP).
  Write Snowlit's own prompts. Prompts are not UI text and do not go into locale files.
- User-facing text (principle 3), one place per part, Korean (`ko`) is the reference and the fallback; every
  file has an English (`en`) twin with the same keys and placeholders (`tests/test_i18n.py` checks):
  - frontend: `frontend/src/locales/<lang>.json`, read with `t(key, vars)` / `tn(key, nodes)` from
    `frontend/src/i18n.ts`; an unknown key fails the build.
  - backend (errors, status lines, the ChatGPT sign-in page): `backend/snowlit/locales/<lang>.json`, read with
    `from .i18n import t as tr` (`t` is a common local name, so the alias avoids shadowing).
  - desktop app (splash and error page only): `desktop/ui/locales/<lang>.json`; the app passes keys, the page
    renders them.
  - extension: Chrome's own `extension/_locales/<lang>/messages.json` (`__MSG_x__`, `chrome.i18n.getMessage`,
    `data-i18n` in HTML); manifest strings can only be localised this way.
  - Keys are `area.name`; whole sentences with named placeholders, never fragments glued in code.
    `tests/test_i18n.py` fails on Korean in code and on missing or unused keys.
  - MCP tool descriptions and the paper card are written for agents: English, in `mcp_server.py` (like prompts).
  - Messages kept in the library (`bib.lookup_error`, `upgrade_error`) are stored as key + values
    (`i18n.stored()`) and turned into text in the reader's language when a response is sent (`i18n.present()`);
    ones stored as text by older versions are shown as they are.
  - The server's language is per request: the UI sends `X-Snowlit-Lang`, the extension its UI language, a browser
    `Accept-Language`; `snowlit mcp` asks for English.

## Things that were never verified against the live services

Tests mock the network, so every feature also needs a live run before a release. `docs/LIVE_CHECKS.md`
records what was run against the real services and in a real browser (latest: 2026-12-01, macOS), and
what was not: the Anthropic and OpenAI API connections (no key), ChatGPT sign-out revocation, the extension's
right-click menu and shortcut, direct clipboard copy in Chrome, Windows, Linux, and the desktop app on another Mac (unsigned).
Add a row there when you run a check; a live response worth keeping becomes a fixture under `tests/fixtures/`.

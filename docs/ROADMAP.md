# Roadmap

Priorities come from the owner's goals: (1) exact BibTeX for LaTeX work, (2) 3-line summary,
detailed summary and whole-paper Q&A. Moonlight-style extras come after these.

## Done

- v0.1: library with nested folders, import (arXiv / DOI / PDF URL / upload / extension), verbatim BibTeX
  from DBLP → DOI → arXiv, status badges, preprint → published upgrade, per-folder `.bib` export;
  reader with summaries, explain/translate/ask on selection, region capture, AI + manual highlights,
  page translation, chat; Jev verification/routing (optional); Chrome extension; token-protected server
  mode; Drive-folder sync.
- P0: citation keys pinned across re-resolve/upgrade/paste; explicit key rename; record history;
  required-field validation per entry type.
- dblp walled off its web API and `.bib` pages for programs (anti-bot page, 2026). Lookup moved to dblp's
  SPARQL service + Crossref + arXiv; BibTeX is now rendered from structured records in one house style
  (owner's decision), with optional fields in settings, alternates (conference vs journal version), and
  source-failure reasons shown instead of silent "unresolved".
- Streaming for all text features (NDJSON); CLI customization (extra args, presets, Claude lean mode,
  custom CLI provider), command preview and speed test in settings.
- Codex without the CLI: Sign in with ChatGPT (OpenAI's documented flow for local/open-source apps) and the
  public Responses API; account models in the picker. Settings → AI 연결 (AI connections) redesigned (account block, readiness
  badges, add-connection picker, rename that updates feature assignments).

- Reader features (logic adapted from a colleague's private project, rewritten): citation cards from in-text
  citations (links and printed numbers) with lookup / BibTeX / add-to-library, link and figure hover previews,
  equation region -> LaTeX, page selection for long papers instead of truncation, PDF outline, per-paper
  position, safe PDF-URL import (public addresses only).

## 0.1 prototype (private)

Basic UX only, enough for someone new to use it without help; everything else waits.

- First run: pick the library folder and connect an AI (ChatGPT sign-in) from the first screen.
- Trash: deleted papers can be restored (the library folder syncs, so a delete reaches every device).
- UX pass over the library, reader and settings, following familiar paper-reader conventions.
- Real library on the bib.json / identity.json layout (backed up first).
- Install from a clean clone following the README (macOS).
- Version 0.1.0 notes.

## 0.4.0 — next release (draft, 2026-12-14)

Candidates, not yet decided: a first-run setup screen (library folder, AI connection, extension) for people who
start with nothing set up; 18 (tags), 17 (notes), 14a (Moonlight import), 12 (prompts out of code), 31 (MCP
`get_current_paper`), 33 (Homebrew and winget); and what Windows testers report.

## 0.3.1 (released 2026-12-14)

Pull requests are merged in a batch right before a release (owner, 2026-12-14). AI settings by provider and a
per-paper model rerun (30's follow-up), library sort and search, translation retry and stop, the text layer in
the PDF's own fonts (20), BibTeX accents on screen, small-caps titles, the ChatGPT plan hint (13a), Windows
fixes, vite 6 and one KaTeX, and a fix for the app going blank when a paper opened in the translated view.
CHANGELOG.md has the list.

## 0.3.0 (released 2026-12-14)

Owner's direction: bibliographic accuracy (with a migration of the stored data), Decision APIs in depth, AI
connections that add and switch models as smoothly as multi-agent tools such as Orca, and bulk actions in the
library.

- **Accuracy and migration.** 5 (published version beyond dblp, with its status scheme) changes bib.json, so it
  comes with bib.json version 3 and a migration in the existing pattern: back up to `backups/`, safe to run
  again after an interruption, the library marked with the new format at the end. New: a Snowlit that finds a
  newer bib.json or library format than it knows opens the library read-only and says why, instead of
  dropping fields when it writes (another device not yet updated).
- **Decision APIs.** 1, 2, 23. One set of question definitions (same work; is the published version of) with
  an adapter per API: OpenRouter Decisions (Jev, Gemini Decision 1 and the other decision models it lists under
  `output_modalities=decisions`) and OpenAI `/v1/decisions` (`gpt-6-luna`; `input`, a `questions` array,
  `predicate` instead of `noul`). Accept/veto only, default off; a failed call leaves the entry for the user and
  never moves to another paid provider. The evaluation set (23) runs offline from recorded responses, and a
  live script compares models on false accepts and abstentions.
- **AI connections.** 30 plus a connection catalog modelled on how multi-agent tools such as Orca work; the
  logic is reimplemented, no code is copied. One declarative spec per provider (binary, prompt delivery, model
  and effort flags, a seed model list and an optional discovery command whose result is laid over the seed),
  effort levels per model, a short discovery cache, CLI detection by PATH, then the usual install folders, then
  a path the user gives, sign-in checked by exit code, installed and available CLIs listed apart with an
  install link. Not taken: anything that drives the Codex CLI or `chatgpt.com/backend-api`, reading another
  tool's credentials, scanning `~/.claude`.
- **No sessions left behind; Snowlit keeps the record.** Snowlit runs papers, not coding agents: a CLI call
  leaves no session of its own (the Claude CLI always gets `--no-session-persistence`, not only in lean mode;
  today a non-lean call leaves a session per temporary folder in `~/.claude/projects`). What the AI answered is
  kept by Snowlit in the paper's folder as plain files, as summaries, chats, highlights and translation notes
  already are; selection explanations are kept too (`ai/explanations.json`). The token usage log (32) is the per-machine side.
- **Library bulk actions.** Check several papers (click, Shift for a range, select all): move to the trash with
  one undo, add to or remove from a folder, export their `.bib`; in the trash, restore or delete them for good.
  After PR #15, which changes the same screen.

## 0.2.0 (released 2026-12-01)

One release, no 0.1.x in between. The packaged app brings more users, and changing the library's stored
data after that means migrations for everyone. So the rule for bibliography work: what changes stored data
or the BibTeX output goes into 0.2.0; what only adds behaviour can wait.

- Done since 0.1.0: rename to Snowlit, the new reader and library design (themes, zoom), paragraph
  translation and the translated PDF.
- Every feature that ships is run live before the release, not only under mocked tests
  (docs/LIVE_CHECKS.md). The 2026-12-01 pass covered Jev, the AI connections, the bibliography path, the
  reader, the library, server access and MCP; still open: the Anthropic/OpenAI API connections, ChatGPT
  sign-out, the extension, clipboard outside the built-in browser, Windows/Linux, the packaged app.
- Platform: 24 (config and secrets), 25 (packaged app), 26 (Windows and Linux), 27 (English UI; turning
  stored messages into key + values gets bigger the later it is done).
- Bibliography: 3, 4, 8 (small, independent checks), 6, 7 (change the stored data), 9a (changes the
  BibTeX output itself, so settle it before more people use it).
- If there is time: 30 (per-feature model and effort), 31 (MCP `get_current_paper`).

Later (0.3.0 or after): 1, 2 (more Decision API providers besides Jev and a pluggable verifier; the Jev
verifier and router that already ship were checked live for 0.2.0), 5 (needs its own status scheme), 28, 29
(features, not platform work).

## P1: bibliography hardening

1. (0.3.0) Decision API as a pluggable verifier, default off: Jev (OpenRouter or TypeSafe direct), OpenAI
   Decisions (`POST /v1/decisions`), Gemini Decision 1. On provider failure fall back to manual review;
   never switch to another paid provider automatically.
2. (0.3.0) Verifier is accept/veto only: identifier mismatch or failed code checks always win; verifier output is
   never written into bib data.
3. (0.2.0, done) Code checks: BibTeX syntax, identifier agreement (record DOI vs paper DOI).
4. (0.2.0, done) DOI sniffed from the PDF is accepted only if its record's title matches the paper (avoid reference DOIs).
5. (0.3.0, done; bib.json version 3) Published-version detection beyond DBLP: arXiv author-supplied DOI / `journal_ref`, Crossref
   `has-preprint` / `is-preprint-of` relations (incomplete — supporting evidence only). Statuses:
   confirmed / candidate (relation unclear) / not found in queried sources / lookup failed; store sources
   and dates. Distinguish accepted manuscript from version of record.
6. (0.2.0, done) User-override layer: fields the user corrected are stored separately and survive re-fetch.
7. (0.2.0, done) Keep linked versions: published record + original arXiv id/record side by side.
8. (0.2.0, done; venue names not compared) When DBLP and Crossref disagree on year/pages/venue, show the diff (code, not AI).

9a. (0.2.0, done; the owner kept dblp as the default, 2026-12-01) BibTeX house style: venue names (dblp full proceedings title vs
    "Full Name (ABBR)" vs abbreviation, via a curated venue table) and author format ("First Last" vs
    "Last, First"); LaTeX-escape non-ASCII names for classic BibTeX or keep UTF-8 (biblatex).

## P1: reading quality

9. 3-line summary: research question / approach / conclusion; adapt for survey and theory papers.
   (Prompt updated; needs real-model evaluation.)
10. Detailed summary: tie results to section/table/figure numbers and pages (prompt updated; evaluate).
11. Q&A evidence: ask for short verbatim quotes as evidence, anchor them in the PDF like highlights,
    click → jump + flash. Mark claims not found in the paper.
12. Prompts out of code: `prompts/*.md` defaults + per-feature overrides in settings.
13. Speed: send the paper text once per conversation without leaving CLI sessions behind (no
    `claude --resume`: sessions are not kept, see 0.3.0); a long-lived `claude --input-format stream-json`
    process for the length of one chat is still possible. ChatGPT route: no `previous_response_id` over HTTP;
    check whether prompt caching or WebSocket continuation helps.
13a. ChatGPT: several saved accounts (picker). (0.3.1, done) the "Using your ChatGPT plan · Manage usage" line
    under the chat box when chat answers on the plan.

## P2

14. (0.3.0, done: `.bib` import with preview, key report and `.tex` key check) Import existing `.bib` and merge: preserve keys, custom fields, case braces, LaTeX escapes; show a diff
    and affected `\cite{…}` (optionally scan a `.tex`) before applying.
14a. Import from Moonlight: its PDF ZIP export and its `.bib` export. PDFs go through the normal import
    (identifier sniffing + resolver), so records still come from dblp/Crossref/arXiv; the `.bib` is used to
    match papers and, if the user chooses, to keep their existing citation keys. Entries that cannot be
    resolved are stored as pasted (status manual) and flagged. Check the export formats against a real
    Moonlight export first.
15. Shortcuts: `Cmd/Ctrl+drag` region capture. (Done: `E` explain, `T` translate and `H` highlight on a selection.)
16. ~~Equation region → LaTeX~~ and ~~auto-detected equations with an fx button~~ (done; `equations.py`, font-based,
    checked on 13 papers). Gaps: adjacent displays with no text between can merge into one box; algorithm
    boxes without step numbers are sometimes offered; Word/scanned PDFs have no math fonts; use ⬚ 영역 (region capture).
17. Per-paper Markdown notes; export highlights + notes to Markdown.
18. Tag UI (field exists).
19. (0.3.1, done differently) Local PDFs: since 0.3.0 the extension imports web pages only, so the README points
    `file://` PDFs to Upload PDF in Snowlit instead of Chrome's "Allow access to file URLs".
20. (0.3.1, done differently) Highlight drift in some fonts: the text layer is set in the PDF's own fonts, so
    highlights and selections are within 1 px of the glyphs (docs/LIVE_CHECKS.md).

## P3

21. ~~Smart citations~~ (done); next: "why is this cited" from the citing passages, collect cards → `.bib`.
22. ~~Cross-reference preview~~ and ~~paragraph / layout-preserving translation~~ (done); next: AI outline for
    PDFs without one.
23. Matching evaluation set (same version, renamed published version, similar-but-different papers):
    measure false-accept and abstain rates per verifier.

## Platform (from the principles in AGENTS.md; all in 0.2.0)

24. (0.2.0, done) Config and secrets in OS-conventional places: config dir per OS (macOS Application Support, Windows
    %APPDATA%, Linux XDG), secrets (API keys, ChatGPT tokens) in the OS secret store (Keychain, Credential
    Manager, Secret Service) with a file fallback. Migrate without losing anything: copy, keep reading
    `~/.config/snowlit`, never delete the old files automatically.
25. (0.2.0, done) Packaged app on the OS webview (no bundled browser), near-zero CPU when idle.
26. (0.2.0, done) Windows and Linux: run the tests and the app; file permissions (0600 means nothing on Windows), paths,
    shells for CLI providers. Only macOS has been run so far.
27. (0.2.0, done) Languages: a UI language setting and `en.json` for frontend, backend and extension; messages already
    stored in the library (`lookup_error`, `upgrade_error`, `render_warnings`) become key + values.
## Smaller features (0.2.0 if there is time)

30. (0.3.0, done) Per-feature AI settings: model and effort per feature (equation, translation, summary…) on top of the
    connection, so small jobs can use a light model without a separate connection. Today a dedicated
    connection does it (`codex-light`: the lightest current ChatGPT model, effort low, used for equations).
31. MCP `get_current_paper`: the paper open in the reader (id, title, page, current selection if any), so an
    agent can work on "this paper". The UI reports it to the server; kept in memory only, never written.

## Features after 0.2.0

28. Equations: exact LaTeX from the paper's arXiv source when there is one (match detected displays to the
    source by number and text, expand the authors' macros so the preview renders), AI recognition only as
    the fallback and only on request. Fetch the source once per paper, same arXiv version as the PDF, keep
    only the `.tex`. Check arXiv's terms for source downloads first. Also gives a ground truth to compare
    equation-recognition models.
29. Overleaf companion (docs/OVERLEAF_COMPANION.md), after the citation-check groundwork.

32. Token usage log (owner's request, low priority): every model call records feature, connection, model,
    input/output tokens and time. Tokens come from each provider's own report (ChatGPT Responses completion
    event, Anthropic and OpenAI-compatible stream usage, the Claude CLI's stream-json result); a provider that
    reports nothing is logged as unknown, never as 0. Per-machine, in the config folder as plain JSONL (never in
    the synced library), old entries folded into monthly totals so the file stays small. Totals per connection,
    feature and period in Settings, and readable through MCP. (Done for 0.3.0: `usage.py`; stored answers also
    keep the model and effort that answered, via `features.answered_by()`.)
33. Distribution beyond GitHub releases (owner, 2026-12-01: after 0.2.0): Homebrew cask in the existing tap
    and winget (`winget-pkgs` manifest, updated on release) first; Chocolatey and an apt repository only if
    asked for. The app updates itself either way (`auto_updates` in the cask).
34. Chrome Web Store listing for the extension (after 0.2.0; permissions narrowed and the privacy page done in
    0.3.0, the listing itself still open): narrow `host_permissions` from `<all_urls>` to
    the local server plus `activeTab`, asking for other sites only when a fetch needs the user's cookies; a
    privacy page (the tab's address goes only to the user's own server); store screenshots (1280x800) and a
    promo tile (440x280); then the in-app guide points at the store. Until then: the release zip, loaded
    unpacked (Settings shows the steps).
35. MCP from the desktop app without Python: serve MCP over HTTP from the running server (`/mcp`, added by URL
    in Claude Code, Cursor, VS Code), keeping `snowlit mcp` (stdio) for clients that need it. The owner kept the
    current setup for 0.2.0 (2026-12-01).
36. Zotero integration (exploratory). Let researchers keep their library in Zotero and use Snowlit to check
    selected papers against dblp, Crossref and arXiv, find published versions and copy consistent BibTeX.
    Explore two ways to start the same check.
    - **From Snowlit**, link existing Zotero items through the [local API](https://www.zotero.org/support/dev/web_api/v3/local_api).
      Reuse Snowlit's folders for nested collections and papers in multiple collections. Open attached PDFs
      in the reader without copying them and keep Snowlit's reading data separate.
    - **From Zotero**, offer a plugin with actions on selected items to check references, copy BibTeX or
      open a paper in Snowlit.

    In either workflow, show sources and a field-by-field preview. Apply only user-approved changes to the
    original Zotero item, preserving citation keys, attachments, annotations, notes, tags and collections.
    Check version support for local writes and detect edits made since the preview. Leave library sync to Zotero.

## Decisions pending

- License: **AGPL-3.0** when the project goes public (decided 2026-12-01: it matches PyMuPDF's license and
  keeps modified hosted versions open). Until then the repository stays private.
- Code marked "Adapted from a colleague's private project (used with permission)": the owner has the
  colleague's permission (2026-11-30), with the project meant to be open source; keep the marker and keep
  the colleague's project unnamed.
- Default port: 8765 today; `24817` suggested (avoids common dev ports, Zotero 23119, ephemeral ranges).
- ChatGPT plan usage is offered to open-source and locally run personal apps; a remotely hosted deployment
  (`--host` home server) is a grey area unless the project is open source (or joins OpenAI's waitlist).

## Explicitly out of scope

Infographic generation, Agent Forum, slide generation, reading streaks, share links, team plans,
mobile apps, author metrics (h-index). Scholar Deep Search maybe later via Semantic Scholar recommendations.

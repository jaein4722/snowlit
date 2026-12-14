# Changelog

## 0.3.1 - 2026-12-15

Choose AI by provider and try another model for one paper, sort and search the library, and fixes from
testers and from a session on Windows.

- AI settings show one card per provider (ChatGPT plan, Claude Code, Anthropic API, OpenRouter,
  OpenAI-compatible, local model, custom command) with its sign-in, key, address or command and, once it can
  answer, its current model list. AI per feature picks from one Model menu across every ready provider. The
  settings file keeps its format; the full connection list is under "Manage connections yourself (advanced)".
- The "answered by" line under a summary, AI highlights, an explanation or the chat box opens a menu of ready
  connections and their models: the feature runs again once with the one picked, without changing settings.
  A model picked for chat is kept for that paper in this browser.
- When chat answers on the ChatGPT plan, a line under the chat box says so and links to the plan's usage page.
- The library can be sorted (recently added, title, newest year, first author, venue, citation key). Search
  needs every word in any field, ignores case and accents (`scholkopf` finds Schölkopf), and also looks in the
  year, DOI, arXiv id, tags and short venue.
- Translation: Stop takes effect at once, a page that fails no longer ends the run and can be tried again
  (also in the translated-PDF view), and a page cut at the model's output limit counts as failed instead of
  keeping its last paragraphs in English.
- Opening a paper with the translated view on no longer leaves a blank window now and then.
- Highlight and selection boxes line up with the words: the text layer uses the PDF's own fonts.
- Accents in pasted and imported BibTeX are kept on screen (`M{\"u}ller` shows as Müller), authors are shown
  first name first, and `\&` and similar escapes keep their character. Papers already in a library keep
  their text until their entry is pasted again.
- Titles set in small caps (as in the ICLR template) are read whole, so such PDFs resolve; a paper left
  unresolved by the older reading is looked up again.
- The published-version check asks arXiv about a preprint entry's arXiv id when the paper has none of its own.
- Windows: code, keys and BibTeX use a Windows monospace font (no more `₩` for `\`), no horizontal scrollbar
  from the page number, and the chat box grows with its text.
- Math in AI answers uses the same KaTeX as the rest of the app (0.19.1); development tools updated to vite 6.

## 0.3.0 - 2026-12-14

Import an existing BibTeX library, check citations in a LaTeX manuscript and compare published versions
across dblp, Crossref and arXiv. You can now organize papers in bulk, revisit saved explanations and
choose a model for each AI feature.

**Before opening a shared library**, update Snowlit on every device. The first open backs up changed files
to `backups/` and migrates the library to format 3. Snowlit 0.2.x opens a format 3 library read-only.

- The Chrome extension installs with access to localhost and 127.0.0.1. It asks for individual HTTPS hosts
  when saving a remote server or importing a direct PDF. Remote HTTP addresses must switch to HTTPS.
  Server tokens move out of Chrome Sync and last for the browser session. The reader signs in separately.
- Decision APIs as a pluggable verifier: the check of near-matching dblp records and the chat router can use
  OpenRouter's Decisions API (Jev, Gemini Decision 1 and the other decision models it lists) or OpenAI's
  Decisions API (`gpt-6-luna`), still off by default. A refused or missing answer is no longer counted as a
  "no" score: the record is left for you with the reason. Existing Jev settings keep working.
- AI settings have a "Decision API" part: off, OpenRouter or OpenAI, with a model list and where the key comes
  from, chosen separately for checking dblp matches and for routing chat questions. It replaces the Jev settings
  under Advanced; the chat panel says which model routes.
- A close dblp title that the decision model accepts must still have matching authors (and identifiers); the
  model is not asked when the authors already disagree. With a Decision API on, a possible published version
  whose record matches the paper's title and first author can be confirmed by the model ("is the published
  version of"); its answer is kept with the other evidence and never written into the entry.
- "Check for a published version" now asks arXiv (the authors' DOI, journal reference, "accepted at …") and
  Crossref (publishers' preprint links) as well as dblp. The BibTeX panel says whether a published version is
  confirmed, possible, not found in the sources asked, or could not be checked, whether it is the version of
  record or an accepted manuscript, and what each source said and when. A version found by DOI can be used too.
- Settings is redesigned: a sidebar of sections with a search box, one section at a time, every setting a row with
  a one-line description, and advanced options folded inside their section. Each change saves as you make it
  (text fields when you leave them, the library folder after a confirmation); the Save button is gone.
- Renaming an AI connection keeps its saved API key (it used to be dropped).
- A saved API key goes only to the address it was saved for. Changing a connection's address or kind clears its
  saved key unless a new one is typed with it (the row says so), and Test and the model list never send the
  saved key to an address still being typed. A failed connection test is logged as failed in token usage.
- A library, or a paper, written by a newer Snowlit opens read-only with a banner saying why, instead of losing
  what this version doesn't know when it writes. AI features whose answer would be kept say so before asking the
  model, so no usage is spent on it.
- Import a `.bib` you already cite from (library toolbar, "Import .bib"): a preview lists what each entry
  would become — a new paper with a record from dblp/Crossref/arXiv, a new paper kept as you wrote it, already in
  the library under the same or another key, or a conflict — and you choose per entry. Your citation keys are
  kept; a paper already in the library keeps its key unless you choose to rename it. Entries are looked up one
  at a time, paced; arXiv PDFs are fetched only if you ask.
- The same dialog checks a `.tex` file: it lists the citation keys missing from the library, and those whose
  paper is there under another key.
- The BibTeX panel has a folded "How this was matched" section: how the record was found (DOI, arXiv id, title
  search, author list, or your own choice), its title similarity and author check, the decision model's answer
  when one was asked, and the other dblp records looked at with why each was not taken.
- With a Decision API set for checking matches, the BibTeX panel's "How this was matched" and the library list
  (a "Check needed" badge that opens under the row) ask you about a lookup: a match code settled on by title can be
  checked with the decision model ("Check with <model>", or "Keep as is"); below the threshold the entry stays,
  marked, with the other records and a way back. When several dblp records could be the paper (the GAN preprint:
  its CACM 2020 article and the NIPS 2014 "Generative Adversarial Nets"), they are listed with title, venue, year,
  similarity, author check and how each was found, to "Use", or to "Let <model> decide" with a choice question
  that includes "none of these". Two settings, off by default, check every match and choose among several
  automatically. A pick is taken only if its authors and identifiers check out and its probability clears the
  threshold; a match by the paper's own DOI or arXiv id is never asked about, and the bulk .bib import asks no
  model. Every call is in the usage log as "verify". When a source couldn't be reached (dblp timing out) and the
  entry is only a fallback, the panel and the row say so with the reason and "Look up again", rather than
  showing it as settled by the paper's own id. A record the model picked at your request says so.
- A record you chose (Use, Keep as is, a pick you asked the decision model for, or the published version you
  switched to) is kept like the citation key: looking the paper up again offers a different find in the list
  instead of writing it, and "Look up again from scratch" drops the choice.
- A DOI that came from a record Snowlit matched (or you picked) is no longer taken for the paper's own DOI, so
  "Look up again" starts from the paper itself instead of going back to that record. Libraries from 0.2 are
  read the same way without being rewritten.
- "Look up again" searches with the paper's own title (from arXiv, the PDF or what you entered), not the title
  of the record matched or picked before, so an earlier choice no longer wins the next lookup. "How this was
  matched" says which title was searched with. Papers added before this version use their arXiv title.
- A record found by its title alone (dblp or Crossref) is taken only when its authors agree with the paper's and
  it doesn't contradict a DOI or arXiv id the paper already has. A decision model can't override a DOI mismatch.
- "Check for a published version" also looks at a published record with a changed title when dblp's copy of the
  preprint matches exactly. A close record nobody confirmed is shown as a possible published version, and a source
  that couldn't be asked is shown as such instead of "not found".
- Changing a paper's arXiv id, DOI or title drops the published version and candidates found for the old ones.
- A library that turns read-only mid-session no longer makes reading text or references fail, and a paper
  written by a newer Snowlit (also in the trash) is never migrated. Papers the format 3 migration had to skip
  are listed by `/api/health`, and their 0.2 published-version answer is still shown.
- Looking a paper up by its arXiv id alone compares author lists again, so a same-title paper by other people is
  no longer offered. A re-lookup never replaces a published entry with the preprint.
- With the decision API on, Snowlit also looks at the dblp records by the paper's own authors, so a published
  version whose title changed is seen.
- Snowlit asks arXiv at most once every 3 seconds, Crossref one request at a time and dblp once a second;
  checking every preprint asks arXiv once for all of them. A dblp request that takes more than 10 seconds is
  given up with a note, so a lookup moves on instead of hanging.
- Library bulk actions: check papers (Shift+click for a range, Cmd/Ctrl+A or the header box for all, Esc to
  clear), then move them to the trash with one undo, add them to a folder or remove them from the current one,
  or export or copy their BibTeX. Dragging a checked paper onto a folder takes all checked papers. In the trash,
  restore them or delete them forever.
- Delete and other destructive buttons in lists show their label again instead of a blank filled block.
- In the library, a paper's title is a link, so papers open from the keyboard; row actions appear when the row has
  focus, and each row's checkbox is always shown.
- Explanations are kept with the paper (`ai/explanations.json`): the Highlights panel lists them with page,
  quote and answer (click to jump, delete), explained text gets a light dotted underline (can be hidden), and
  explaining the same passage again shows the saved answer without asking the AI, with "explain again" to
  replace it. A captured region is kept by its rectangle, not the image. The MCP paper card shows them too.
- Restoring papers from the trash says when a paper came back with a new citation key because another paper
  took its old one, naming both keys.
- Concurrent edits survive slow lookups and AI requests. Citation keys stay reserved in the trash, and replacing a PDF clears results derived from its previous contents.
- Automatic trash expiry waits for a readable deletion timestamp. Replacing a PDF keeps corrected LaTeX for matching equation regions, and a failed PDF write preserves the previous paper and its corrections.
- Snowlit opens incompatible or incomplete synced libraries read-only and keeps papers readable while settings are saved. Launch overrides stay local to the running server, and the local API checks browser origins.
- PDFs open even when the system associates `.mjs` files with plain text, which can prevent the PDF viewer
  from starting on Windows. The reader now explains common loading failures and hides the page counter until
  it knows the page count.
- Each AI feature can pick its own model and reasoning effort from its connection's model list, on top of the
  connection's own settings; Settings shows which connection, model and effort answer each feature.
- Connections list their models: the Claude CLI's models with their effort levels, the Anthropic and
  OpenAI-compatible APIs' model lists, and the ChatGPT account's models. The Claude CLI and the Anthropic API
  get a reasoning effort setting.
- Settings lists the command-line programs on this computer, installed and not installed (with an install link),
  and whether the Claude CLI is signed in. Programs are also found in the usual install folders when they are
  not on PATH.
- The Claude CLI no longer leaves a saved session behind for each request, also outside lean mode.
- Token usage log: every AI call is counted on this computer (feature, connection, model, effort, input and output
  tokens as the provider reports them, time taken), in `usage.jsonl` next to the settings, never in the library
  and never sent anywhere. AI settings show this month, last month and all time by connection and model and by
  feature; calls without a token report show as unknown, not 0. A cost column appears when a provider reports
  cost (OpenRouter's Decisions API does). MCP agents can read it with `get_usage`.
- Summaries, chat answers, highlights, translations and selection translations keep the model and effort that
  answered, and the reader's "who answered" line shows them from the saved answer instead of today's settings.

## 0.2.1 - 2026-12-11

- The macOS app can create, rename and delete folders again, and every other action that asks first (delete
  forever, delete a chat, rename a citation key, rename or remove an AI connection) works there too. Its webview
  shows no browser prompts, so these now ask in the page, the same on every system.
- Releases are published as the latest release, so the download links and the app's update check find them.

## 0.2.0 - 2026-12-01

The first release with a desktop app for macOS, Windows and Linux that updates itself, an English interface,
settings and keys in each system's own places, and a firmer bibliography (house styles, corrections that survive
re-lookups, identifier checks).

- **Desktop app** for macOS (Apple silicon, macOS 14+, a signed and notarized disk image), Windows (a per-user
  installer, or a portable zip) and Linux (`.deb` and AppImage). It shows the same UI in the system's own
  webview and runs the server itself; browser tabs and the extension still connect to it.
- The desktop app updates itself from GitHub releases: it looks at start and once a day, downloads a new
  version in the background (signature checked) and offers to restart into it. Settings has a switch and a
  "check now" button. The `.deb` and the portable zip only say that a new version is out.
- **English interface.** Settings → Language: follow the system, 한국어 or English. Server messages, the extension
  and the desktop app's start page follow it; answers and translations default to the interface language when no
  language is set, and the detailed summary names its sections in the answer language. Failed lookups stored in the library are kept as message keys, so they read in either language
  (ones stored by older versions stay as written).
- Settings move to the system's place for app settings (macOS `~/Library/Application Support/Snowlit`, Windows
  `%APPDATA%\Snowlit`; Linux stays `~/.config/snowlit`), copied once from `~/.config/snowlit`, which is left as
  it was. API keys, the server token and the ChatGPT sign-in go to the system's secret store (Keychain, Credential
  Manager, Secret Service), or to a `secrets.json` readable only by you where there is none; `config.json` keeps
  only a reference. An older Snowlit on the same machine no longer sees the keys.
- Renamed from Folio to **Snowlit**: the package, the `snowlit` command (`snowlit mcp` for agents) and
  the `SNOWLIT_*` environment variables. On first start, settings and sign-ins are copied from
  `~/.config/folio` (to the place above); the old `FOLIO_*` variables and the old extension still work,
  and an existing library stays where it is.
- New look (docs/DESIGN.md): snow, mountain-slate and night colours from the banner, with lamplight amber only for what the AI does,
  light and dark themes (follow the system or pin one in Settings), a reader with side rails, a summary and
  chat panel that names the connection answering each part, and a selection menu with shortcut keys
  (E explain, T translate, H highlight, Enter ask).
- Translation reworked: selection translations are kept as notes (underlined in the text), a paragraph
  translation mode shows each paragraph's translation on hover, and "Translate all" writes the whole paper
  to `translation.md` in the paper's folder. Paragraphs follow the text (a paragraph that runs on into the
  next column, or a wrapped title, is one paragraph). The explain/translate card can be dragged and resized.
- Translation in place: a translated PDF built locally, with the translation set into each page as real text
  (inline formulas, figures, display equations and links kept). Choose it from the toolbar's 번역 menu.
- Translation term choice and glossary in Settings; Chinese and Japanese translations get their own faces and
  line breaking.
- Settings close with Esc; the app no longer shows a stale page after an update; the extension popup follows
  the new theme.
- The PDF zooms on its own (pinch, Ctrl/Cmd + wheel, Ctrl/Cmd + +/-/0), keeping the point under the cursor.
- A text selection no longer disappears when the menu opens, and scrolling no longer redraws pages that are
  already drawn.
- Two-column papers: the text given to the AI no longer runs the two columns together, so summaries, answers
  and highlights read the paper as written (highlights that were dropped are now kept). Text is extracted
  again on first use.
- Theses from Crossref become `@phdthesis` / `@mastersthesis` with the school and year.
- Importing a paper that is already in the library under another identifier (its DOI, then its arXiv id)
  no longer makes a second copy; the existing paper gets the arXiv id and the PDF.
- Citation cards find references written with full given names (ICML style) and accented surnames.
- Jev (optional): says when it could not be asked instead of silently treating it as a "no", and uses the
  OpenRouter connection's key when it has none of its own.
- A Crossref failure during a title lookup is reported instead of ending as "not found"; a connection test
  that gets an empty answer fails instead of showing "OK".
- BibTeX house style in Settings: how venues are written (as dblp gives them, full name with acronym, or
  acronym, from dblp's venue series data), "Last, First" for names a source split, and a published paper's
  arXiv id as `eprint` fields or a note. Defaults keep 0.1's output.
- Correct fields of a fetched entry in the bibliography panel; corrections are kept apart from the source
  record, survive re-lookups, can be taken back, and are flagged when the source later changes.
- A published paper keeps its arXiv record next to it. A title match whose DOI or arXiv id contradicts the
  paper's is not taken; a DOI printed on page 1 is used only if it is the paper's own; where dblp and Crossref
  disagree on year, pages, volume or number, the panel says so.
- `bib.json` is now version 2 (corrections and versions). Update Snowlit on every device that opens the
  library: an older one would drop them when it rewrites the file.
- The library list no longer shows the wrong papers after deleting one and switching views quickly; a
  `/?token=` link logs the browser in and leaves the address bar.
- Windows: custom CLI commands keep the backslashes of their paths; a CLI started through a `.cmd` file (as
  npm installs `claude`) is ended with everything it started; text files are read as UTF-8 on Korean Windows.

## 0.1.0 - 2026-12-01

First prototype (private) for a few researchers. macOS only so far; Korean UI.

**Library and BibTeX**
- Import by arXiv id/URL, DOI, PDF URL or upload; the Chrome extension imports the open page or a link.
- Bibliographic data comes from dblp (SPARQL), Crossref and arXiv only, and is rendered by code in one
  house style (presets Compact / Standard / Extended / Custom; Classic BibTeX accents, compile-tested).
- Citation keys are pinned; preprints can be upgraded to the published version; `.bib` export per folder.
- Bibliographic guardrails: one writer (`bib/bib_store.py`) for `bib.json` / `identity.json`, typed inputs
  only, requests to change bibliographic data refused before any AI call (docs/BIB_GUARDRAILS.md).
- Folders, trash (restorable for 30 days), library in any folder (Drive/Dropbox sync friendly).

**Reading**
- 3-line and detailed summaries, Q&A over the whole paper with page citations, explain/translate a
  selection, page translation, AI highlights, highlights and notes of your own.
- Citation cards for in-text references (verified record, BibTeX copy, add to library), link previews,
  PDF outline, reading position kept per paper.
- Equations: hover a display equation for an fx button; LaTeX preview, edit and copy (lightest ChatGPT
  model by default).

**AI**
- Your own AI per feature: Sign in with ChatGPT (plan usage), Claude Code CLI, Anthropic API,
  OpenAI-compatible (incl. OpenRouter), custom CLI.
- `folio mcp`: an MCP server so coding agents can search, read and summarise your library
  (optional extra `folio-reader[mcp]`).

**Known limits**
- Only macOS has been run. Windows/Linux, packaged app and English UI are on the roadmap.
- Not yet seen live: ChatGPT refresh-token rotation, Claude CLI streaming deltas.
- Integrity tags, quarantine and the UI confirmation gate of the guardrails are not built yet.

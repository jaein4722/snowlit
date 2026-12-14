# Live checks

What has been run against the real services and in a real browser, and what has not. Tests mock the network;
this file records the runs that did not. Update it when a check is run again or a new feature ships.

Results: **verified** (worked as is), **fixed** (failed, fixed with a test, then verified live), **not verified**
(with the reason). Translation is not covered here (it is being reworked separately).

## 2026-12-14 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library; ChatGPT plan line by the chat box)

| Area | How it was checked | Result |
| --- | --- | --- |
| ChatGPT plan line under the chat box | The chat feature set to a ChatGPT connection, with a simulated sign-in (a made-up token in the file secret store; no real account) | verified: "Using your ChatGPT plan" shows under the chat box with a link to the plan's usage page that opens in a new tab. Not verified with a real ChatGPT account |

## 2026-12-14 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library; opening a paper in the translated view)

| Area | How it was checked | Result |
| --- | --- | --- |
| Opening a paper with the translated view on | A paper with a saved translation, view set to "translation in place", reloaded and scrolled ten times; then switched to the original and back | fixed: the original was replaced by the translated file while it loaded, and pdf.js then used a destroyed document ("reading 'sendWithPromise'"), which blanked the whole app on some reloads. Now the new file waits for the one loading: ten reloads with no error, pages drawn each time, switching works both ways |

## 2026-12-14 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library; vite 6 and one KaTeX)

| Area | How it was checked | Result |
| --- | --- | --- |
| Built UI after the dependency update | Opened a paper: PDF pages and text layer, a summary with an inline formula, the fx dialog on equation (1) with LaTeX typed by hand | verified: pages, text layer and the KaTeX formula render; the dialog previews the typed LaTeX; the bundle carries KaTeX 0.19.1 only (0.16.47 before) |

## 2026-12-14 (macOS, Chrome, isolated server, scratch copies of two published papers set in Times)

| Area | How it was checked | Result |
| --- | --- | --- |
| Highlight and selection alignment | 21 three-word highlights at the start, middle and end of lines on page 2 of a one-column and a two-column paper; each highlight's drawn box compared with its glyph boxes from PyMuPDF, at two zoom levels and on a page turned 90°; a drag selection checked by eye | fixed: the text layer was set in sans-serif, so mid-line highlights were off by up to 5 px (about a letter) at 130 %, and the selection with them; set in the PDF's own fonts, they are within 1 px except at punctuation outside the highlight. the turned page too. Ligatures (ﬁ) now match too |

## 2026-12-14 (macOS, Chrome, isolated server: temporary HOME, file secret store, a six-page scratch paper, a fake translator command that can be slowed or made to fail)

| Area | How it was checked | Result |
| --- | --- | --- |
| Interrupted translation | A page request dropped after 2 s and retried at once (curl); full translation stopped after 1.5 s, then continued; one page failing; every page failing; translated-PDF view after the AI failed and came back | fixed: Stop kept waiting for the pages in progress and the translated-PDF view never tried a failed page again (no way to retry); now Stop ends the AI calls at once (no command left running), a failed page is skipped and named, three failures in a row stop the run, and a failed page in the translated-PDF view has Try again. The server side was already fine (dropped request: command ended, lock released) |

## 2026-12-14 (macOS, Chrome, isolated server: temporary HOME, file secret store, scratch library of five papers)

| Area | How it was checked | Result |
| --- | --- | --- |
| Library sort and search | Each sort order (newest year, title, first author, venue, recently added) on papers with and without a year or authors; the choice kept after a reload; Shift+click range in year order; searches `scholkopf` (stored with ö), `image 2016` (two fields), `zzz` (no match message) | verified: empty fields last, range follows the order on screen, search ignores accents and needs every word |

## 2026-12-14 (Chrome for Testing on macOS, disposable profile and local test server)

| Area | How it was checked | Result |
| --- | --- | --- |
| Extension settings | Loaded the unpacked extension, inspected grants, saved a loopback address with a test token, then tried a non-local HTTP address | verified: only localhost and 127.0.0.1 granted, token in session storage only, remote HTTP rejected and the previous setting kept |
| 0.3.0 extension ZIP and server wheel | Checked both versions at runtime and loaded the unpacked ZIP into Chrome for Testing and connected to a local Snowlit process with a temporary library. Sent the public arXiv address for 1706.03762 twice via the popup's worker message. | verified: both reader tabs displayed text on page one of 15 and neither URL contained a token. The second import left a single library entry. |
| Extension import | Opened the real popup programmatically and clicked Import on a local DOI path and a test PDF response. Supplied an arXiv URL to the worker from the popup. | verified: identifier and file requests reached the expected endpoints, tabs opened without the token. The programmatic popup does not grant activeTab on an arbitrary site. A manual toolbar click, host prompt, menu, shortcut and institutional login still need release checks. |

## 2026-12-14 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library, outbound network sent to a closed port; 0.3.0 branches merged together, third round)

| Area | How it was checked | Result |
| --- | --- | --- |
| Offline import and reader | Two arXiv papers added by PDF upload (not by arXiv id) with dblp, Crossref and arXiv unreachable: both added unresolved with their arXiv ids from the first page; the GAN reader shows the pages and their text layer | verified |
| Settings save | Decision API → check unclear matches set to OpenRouter and back to off: "Saved" on the row, `PUT /api/settings` 200 and the value in the settings; the model list says it couldn't be loaded | verified |
| Origin and JSON checks | Uploads, the `.bib` preview stream, review lookups and settings saves all worked; the requests captured from one point on (settings open and save: `POST /api/providers/status`, `POST /api/providers/models`, `PUT /api/settings`) answered 200, none 403/415 | verified |
| Esc order in the library | Both rows checked, GAN's "lookup failed" review opened from its badge: Esc on the badge or inside the review closes it and keeps both rows checked; the next Esc clears the selection | verified |
| Esc with the review open but focus elsewhere | A copy of the second-round library (GAN with two candidates), review open, then the row's checkbox clicked and Esc: the selection is cleared and the review stays open (the review takes Esc only while it has focus) | as built; left to decide |
| Settings link from a review | Verification off: the review's "set up a decision model" link opens Settings on the Decision API section | verified |
| .bib preview offline | A made-up `refs.bib`: the key already in the library matched by key, the others shown as "couldn't ask" with each source's reason, nothing applied | verified |

## 2026-12-14 (macOS, Chrome, isolated server, scratch library of four papers)

| Area | How it was checked | Result |
| --- | --- | --- |
| Library keyboard and look (UI review) | Tab from a row checkbox to the title link and the row's Move to trash; Enter on the title opened the paper; Enter on Move to trash left focus on the select-all box; Esc in the selection bar cleared it with focus on select-all; Cmd+click on a title checked it without opening; row Move to trash on a checked row 5.45:1 (light) and 7.10:1 (dark); the English search placeholder fits; the status line shows no stray separator; ko and en, light and dark | fixed |
| Restore with a taken citation key | Three trashed papers whose keys other papers had taken (seeded in a scratch library): single Restore in Korean showed `gammab → gammabb`; bulk Restore of the other two in English listed both pairs in one notice, which stays until Close | fixed |

## 2026-12-14 (macOS, headless Chromium over CDP, an isolated server: temporary HOME, file secret store, scratch library; Settings UI review fixes)

| Area | How it was checked | Result |
| --- | --- | --- |
| Settings: a failed save next to a newer edit | The settings PUT delayed in the page and the first one failed: BibTeX Compact then Extended while Compact was on its way kept Extended, sent it and saved it; in AI per feature (one `features` object) Summaries' change failed while Explain's newer change stayed and was saved | verified |
| Settings: closing while saving | Close during a slow save said "Saving…" and closed once it was saved; a save refused with 403 while closing kept Settings open on that section with the row's reason, a banner with "Try again" focused and "A change was not saved" in the footer; Try again saved it; a second Close closes anyway; closing returns focus to the Settings button | verified |
| Settings: keyboard and names | Theme and BibTeX choices are radio groups named after their row (and described by its description): arrow keys change the choice, one Tab stop each; the AI connection head is a toggle button with Test beside it (Enter opens the row); per-feature selects are named "Connection for Summaries (…)" and so on, with visible Connection/Model/Effort labels; the Settings sidebar is no longer a second complementary landmark | verified |
| Settings: Server connection | An address typed and Tab into the token: no reload; Esc puts both back; "Connect" applies them together; the local token is "Require a token on this server" | verified; connecting to a real second server was not run |
| Settings: looks | ko/en, light/dark, 1280 and 420 px: BibTeX, Reading (segments stack one per line at 420), AI connections (the head wraps under the name at 420), AI per feature, Server connection, Token usage (the hint explains `+?`) | verified |

## 2026-12-11 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library; 0.3.0 branches merged together, second round)

| Area | How it was checked | Result |
| --- | --- | --- |
| Match check with the Decision API set but no key | Verify set to OpenRouter with no key anywhere; 1406.2661 (GAN) and 1406.4729 (SPP) added by arXiv id against live dblp/arXiv/Crossref. GAN: CACM 2020 kept, "check needed" with CACM 2020 and NIPS 2014 listed; SPP: ECCV 2014, "settled by DOI" chip. "Let ~typesafe/jev-latest decide" said it couldn't ask (no OpenRouter key) and left the entry as it was | verified; no decision call was made live |
| Library row review with multi-select | The badge opened the list under the GAN row without opening the paper; both rows checked (box and Cmd+click) with the list open; "Use" on NIPS 2014 from the row kept both checks and closed the badge; Esc cleared them | verified |
| BibTeX panel | "How this was matched" with the candidate list and the other records considered; "Keep as is" pinned CACM 2020 and offered "Look up again from scratch" | verified |
| Look up again from scratch | After "Use" and after "Keep as is" | fixed (published-version, decision-api): the lookup went by the DOI the first record had put in `identity.json` (10.1145/3422622, the CACM article's), so it showed "settled by the paper's DOI" with no list. Checked again on a fresh library with verify on: after "Use" (NIPS 2014) it is back to the list of two with `identity.json` holding no DOI; "Keep as is" keeps NIPS 2014 |
| Lookups with the paper's own title | A fresh library, verify on OpenRouter with no key: GAN imported (its own title "Generative Adversarial Networks" from arXiv, shown title the CACM entry's), "Use" on NIPS 2014 (shown title "Generative Adversarial Nets"), then "Look up again from scratch": the search used "Generative Adversarial Networks" (CACM 100%, NIPS 92.6%), the entry went back to CACM 2020 with the list of two, and "How this was matched" says it searched with the paper's title on arXiv | verified |
| Settings after the merge | Korean and English: every section opens; with verify on OpenRouter the two new options are rows under the threshold and search finds them ("자동", "candidates", "every match"); ticking one saves at once (one PUT, "Saved" on its row); a made-up key saved on `openrouter`, then the connection renamed to `router`: `config.json` and the file secret store hold it only under `router`. With verify off, its sub-options (threshold included) are not shown, so search doesn't find them | verified |
| Library row review with multi-select | The list opened under the GAN row lines up with the title column; both rows checked with it open | verified |

## 2026-12-11 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library; Settings redesign)

| Area | How it was checked | Result |
| --- | --- | --- |
| Settings: sections and search | Korean: General, Library, BibTeX, AI connections, AI per feature, Decision API, Server connection; English: General, Reading, BibTeX, AI connections, AI per feature, Token usage, Extension, Server connection; dark: Decision API (Korean), AI connections, AI per feature and BibTeX (English). Arrow keys and real Tab/Shift+Tab (focus stays in the dialog); "token" searched across sections, and typing a search asks only `/api/decisions` (no model lists, usage or program checks); a 400 px frame shows the section picker, AI connection rows wrapping to two lines, no sideways scroll in the dialog; the update rows with a faked desktop bridge | verified |
| Settings: save on change | PUT bodies recorded in the page: none on opening, one per click holding only the changed key; the citation key pattern sent nothing while typed, Esc put it back without closing, leaving the field saved it with "Saved" on its row; an API key saved on Enter went to the file secret store (`store:` in `config.json`), no second PUT on leaving; a two-line glossary typed with real keys saved once, on leaving; the library folder asked first, Cancel sent nothing, accepting switched the server at once and reloaded onto the new folder with Settings back on Library; a wrong server address reloaded into "can't connect" with Settings still usable, and clearing it recovered; with the server stopped a click said "Not saved: …" on its row and the old value came back; the language switch reloaded and reopened Settings; deleting an unused connection asks first; a glossary line typed and closed at once from the backdrop was saved; a server access token set in Server connection saved, this browser kept working with it (the next save said "Saved") while a request without it got 401, and clearing it gave 200 again; "Connect AI" on the welcome card opens AI connections | verified. Clicks in Chrome were refused by another extension for part of the run, so the token was typed through page scripts |
| Settings: renaming a connection | A key saved on `openrouter`, then renamed to `router` in the UI: `config.json` has `store:config:providers.router.api_key`, the secret store holds only that name, chat routing followed the new name, `renamed_from` not stored | fixed: the rename dropped the key (it came back masked under a new name); the UI now sends `renamed_from` and the server moves the key |

## 2026-12-11 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library; 0.3.0 branches merged together)

| Area | How it was checked | Result |
| --- | --- | --- |
| Format 3 migration | A library of three arXiv papers made by `main`'s code (format 2), then opened by the merged build: `library.json` format 3, every `bib.json` version 3, the old files in `backups/` | verified |
| Bulk trash and restore | Header box, one paper unticked, two moved to the trash, restored from the trash view | fixed: the "moved to the trash · undo" notice stayed after restoring from the trash view; it now drops papers no longer in the trash and goes when none is left (checked again; undo from the notice still works) |
| AI settings | Connection catalog, a custom command connection (a fake program with a fixed answer) chosen for Explain with its model, the Decision API part (OpenRouter shows its model, threshold and key field; not saved), the token usage table counting the call | verified |
| Kept explanation | Explain with the fake connection: the card names custom · fake-1, `ai/explanations.json` keeps provider and model, the Highlights panel lists it, `usage.jsonl` has the call | fixed: jumping to the passage from the Highlights panel used `scrollIntoView`, which also scrolled the page's text layer (overflow hidden), so every mark sat a line above its printed text and a click on the words missed it; and the dotted border hung below the mark's taller box. Checked again at 130%: after the jump the underline sits under "model, and dataset for" and one click on the printed word reopens the saved card |
| .bib import and .tex check | A made-up `refs.bib` of public papers (an `@string` macro, a key already in the library, a key used by another paper, an arXiv-only entry, an unknown entry) against live dblp/Crossref/arXiv, paced: same key, other key, key taken (skipped), found on dblp (BERT's arXiv entry resolved to NAACL under the user's key) and not found rows; applied with keys kept and the unknown entry badged; the key report's rename renamed only on the click, and the `.tex` check then listed the old key as "now" the new one. Korean UI viewed too | verified; the "couldn't check" row was not seen live (no source failed). Fixed: "can't be kept as written" showed on rows already in the library or found on a source; checked again with `@article` entries without a journal, it shows only on the entry found nowhere, and "to check" counts only that one |

## 2026-12-11 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library; Decision API settings)

| Area | How it was checked | Result |
| --- | --- | --- |
| AI settings: Decision API | Verification set to OpenAI and routing to OpenRouter, a made-up OpenAI key saved: `config.json` holds `store:`, the key is in the temporary `secrets.json`, the screen says "the key saved here" for OpenAI and "no key yet" for OpenRouter; OpenRouter's public model list (`output_modalities=decisions`) loaded 48 models into the picker | verified; no decision call was made (no keys) |
| Match check and candidate list (library row and BibTeX panel) | Five papers seeded in review states (several candidates: GAN with its CACM 2020 and NIPS 2014 records; one title match to check; one doubted; one settled by its DOI; one without a review), verification set to OpenRouter with no key. Library: "Check needed" opened the list under the row without leaving the list, two rows open at once; "Let the model decide" said it couldn't ask (no key) and nothing was sent; "Keep as is" removed the badge in the list; "by its DOI" shown on the DOI-settled row. BibTeX panel of the doubted paper: the match section opened at the top with the probability, revert, keep and the list. Korean and English | verified in the UI; no decision call was made (no key), and "Check" / "Use" against live services not run |
| Reader badge | With routing on, the chat composer names the routing model (OpenRouter Decisions · `~typesafe/jev-latest`); only the Korean UI was viewed, and the Korean wording was shortened afterwards ("배정: …") | verified |
| Decision API evaluation set | `scripts/eval_decisions.py` against OpenRouter (owner's key, run by the coordinator at cfe3c6f), 16 pairs, threshold 0.9: `~typesafe/jev-latest` and `google/gemini-decision-1` both 0 false accepts on both questions; same_work 7/7 accepted by both; published_version 5/6 (Jev) and 4/6 (Gemini Decision 1). Near miss: Jev rated the Dropout JMLR journal extension 0.89 as the published version of its arXiv report. Responses kept as `tests/fixtures/decisions/live_openrouter_*.json` | verified for OpenRouter; OpenAI `/v1/decisions` not run (no key) |
| Decision API choice set | `scripts/eval_decisions.py --choices` against OpenRouter (owner's key, run by the coordinator at e58a6b2), 8 cases of "which of these records is our paper, or none", threshold 0.9: `~typesafe/jev-latest` and `google/gemini-decision-1` both gave a probability with every pick, 5/5 right picks, 0 false picks, 3 left to the user. Near misses below the threshold: both picked the Dropout JMLR journal paper for its arXiv report (Jev 0.70, Gemini Decision 1 0.83). Responses kept as `tests/fixtures/decisions/live_openrouter_choices_*.json` | verified for OpenRouter; OpenAI not run (no key) |

## 2026-12-14 (macOS, local HTTP server, synthetic paper in a temporary library)

| Area | How it was checked | Result |
| --- | --- | --- |
| Library safety | Read a PDF, attached its replacement, checked that the text cache was cleared, then trashed and restored the paper. Saved a BibTeX preset with a launch-only library and token and inspected the settings file. | verified |

## 2026-12-14 (Windows 11 and macOS, scratch libraries)

| Area | How it was checked | Result |
| --- | --- | --- |
| Windows desktop (WebView2 158) | Opened a generated three-page PDF in the 0.2.1 portable shell. Compared the original and patched readers and servers with the default MIME mapping and with Python mapping `.mjs` to `text/plain` in the server process only. | fixed: both worked with system defaults. With the override, 0.2.1 showed a load error and zero pages. The patch served JavaScript, reported three pages and rendered the first page's canvas and text. The reporting PC's mapping is unknown. |
| PDF viewer startup (Chromium on macOS) | Set Python's `.mjs` mapping to `text/plain` before the server started. Opened a 13-page PDF in the built reader. | fixed: reproduced the load failure, then verified the worker arrived as `text/javascript` and the first and last pages rendered. |
| PDF errors (Chromium on macOS) | Blocked the worker, returned HTTP 404 and 503, served invalid PDF bytes and interrupted the PDF request in separate browser sessions. | verified in Korean and English: distinct messages, no token in the message and no zero page count. |
| AI providers and per-feature model menu (macOS, Chrome, isolated server, fresh settings) | Opened AI connections and AI per feature on a new config: ChatGPT not signed in, no API keys, Claude Code installed | verified: one card per provider; ChatGPT shows its sign-in, Claude Code "Ready" with its four known models, Anthropic, OpenRouter and OpenAI a "Enter a key" button, local model and custom command "Add"; the old connection list under "Manage connections yourself (advanced)". The per-feature menu grouped ChatGPT and Claude Code models with the provider in each option; choosing "Claude Code CLI · opus" for summaries saved `features.summary = claude` and `feature_models.summary.model = opus`. Real model lists from API providers were not fetched (no keys) |

| Another model for one paper (macOS, Chrome, isolated server, two fake CLI connections) | Opened the menu on the 3-line summary's "answered by" line and picked the second connection; picked it for the chat, asked a question, then chose "As in AI settings" | verified: the menu listed the feature's connection, Claude Code (installed) and the second connection, and said five connections that can't answer yet were left out (ChatGPT not signed in, no API keys); the summary was written again and named `fake-b · big-1`; the chat line read "… · this paper only", the answer named `fake-b`, the choice was kept in this browser for this paper and cleared by "As in AI settings"; `config.json` was not changed. Real providers not called |

| Windows real use (desktop app 0.3.0, Korean Windows 11, WebView2 158) | Imported from arXiv, uploaded a PDF with a Korean name, made nested folders with Korean names, moved papers to the trash and back, exported and imported `.bib`, switched to dark mode, asked a question and opened the translated PDF (a fake CLI connection). The fixes were checked in the same app pointed at this branch's server, and the chat box again in Chrome on macOS | fixed: code and citation keys fell back to a Hangul monospace font that draws `\` as a won sign (now a backslash, with Windows and Linux fonts named); the page number stuck out past the page and gave the reader a horizontal scrollbar with classic scrollbars (now 744 = 744 px on Windows, 941 = 941 px on macOS); the chat box kept one line and scrolled its wrapped placeholder (now 45 px for the placeholder on Windows; 40, 76, 160 px for empty, four and twelve lines and back to 40 px when cleared on macOS); a paper with no authors showed a lone "·" under its title. Accents lost by `.bib` import are fixed separately |

| `.bib` import with LaTeX accents (macOS, isolated server and empty library) | Previewed and applied a CRLF `.bib` with `@string`, a dblp-matched entry and an unmatched `@misc` written with `{\"U}ber`, `K{\"o}ln` and `M{\"u}ller, J{\"u}rgen`, then listed the library | fixed: the preview and the library showed "Uber eine kleine Arbeit in Koln" by "Muller, Jurgen" (first seen in the Windows app); now "Über eine kleine Arbeit in Köln" by "Jürgen Müller". The two dblp entries were added from their records as before |

## 2026-12-11 (macOS, Chrome, an isolated server and scratch library; .bib import)

| Area | How it was checked | Result |
| --- | --- | --- |
| .bib import | A made-up `refs.bib` of public papers (an `@string` macro, an arXiv-only entry, a title-only entry, an unknown entry, a duplicate key, an unbalanced entry) against a library holding ResNet as `he2016deep`. Preview streamed progress against live dblp/Crossref/arXiv; ResNet shown as in the library under another key, SAM and Attention found on dblp (SAM's arXiv entry resolved to the ICCV record under the user's key), the unknown entry "not found", the duplicate and the broken entry flagged. Applied: keys kept, the unknown entry stored as written and badged, the key report offered the rename, which renamed only on the click | verified |

## 2026-12-11 (macOS, Chrome, a scratch library; published-version check and format 3)

| Area | How it was checked | Result |
| --- | --- | --- |
| arXiv `journal_ref` / `doi` / comment | arXiv API for 10 papers; 1207.7214 has both a DOI and a journal_ref, 1606.00915 only "Accepted by TPAMI", most CS papers neither. Kept as fixtures (`published_live.json`) | verified |
| Crossref relations | `filter=relation.object:10.48550/arXiv.<id>` finds the work that registered `has-preprint` for 2410.23858 (the filter is case-sensitive, so both spellings are sent); none for 2304.02643 | verified |
| Published-version check in the app | Imported 2410.23858 (dblp CoRR only): candidate, Physical Review Research 2025 via the Crossref relation, record agrees; per-source list shown. "Use this version" switched to the Crossref record with the key kept and the preprint in the history | verified |
| Which dblp record (resolver) | 1406.2661, 1701.07875, 1312.6114, 1511.06434 by arXiv id, verifier off and on (a fake that records calls), paced; kept as `versions_live.json`. Same-author recall finds NIPS "Generative Adversarial Nets" and ICML "Wasserstein Generative Adversarial Networks"; ICLR 2014/2016 records under CoRR keys render as ICLR. Title-only lookups of eight off-by-a-bit titles: two reached the grey zone | verified; fixed: arXiv-id-only lookups dropped the author list, and a grey-zone record by other authors was shown to the verifier. One dblp record query timed out once at 30 s (DCGAN), which leaves the arXiv record with a note |
| Read-only library | `library.json` set to format 4 and the server restarted: health reports it, the banner shows the reason, writes answer 409 | verified (the banner first covered the sidebar's settings button: moved to the bottom centre) |

## 2026-12-11 (macOS, Chrome, an isolated server with a scratch library of four arXiv imports)

| Area | How it was checked | Result |
| --- | --- | --- |
| Library bulk actions | Check, Shift+click range, Cmd+A and Esc (ignored while typing in the search box), header box, add to folder through the picker (keyboard), drag of a selection onto a folder (drag events sent from script), remove from folder, export link by ids (two entries; the note about a paper without BibTeX), copy of the selection, trash with one undo restoring all, a partial failure (one checked paper trashed elsewhere first: the rest moved, the failure named), focus back on the header box after an action from the keyboard, in the trash restore and delete forever through the in-page confirm; `export.bib` with 6000 ids (90 KB URL) through the real server | verified |
| Destructive buttons | Row "Delete" buttons and the confirm dialog's Delete showed no label (text the same colour as the fill, since 0.2.1) | fixed: only the dialog's button is filled |

## 2026-12-11 (macOS, Chrome, an isolated server: temporary HOME, file secret store, scratch library)

| Area | How it was checked | Result |
| --- | --- | --- |
| AI settings: programs | A stand-in `claude` (exits 1 for `auth status`) in the temporary HOME's `~/.local/bin`, with PATH `/usr/bin:/bin`: listed as installed, "found in an install folder", "not signed in" | verified with a stand-in; the real `claude auth status` exit codes were not checked |
| AI settings: per-feature model and effort | Summary set to claude · opus · high, saved: `feature_models` in the config file; after a reload the choices came back; switching the connection back cleared them | verified |
| Token usage log | Echo connection with a per-feature model and effort: a 3-line summary and highlights, then `GET /api/usage` and AI settings → Token usage | verified: two lines in the temporary config folder's `usage.jsonl`, tokens unknown (—), the summary stored with its model and effort; real providers' token reports were not run (no keys or sign-in in the isolated server) |
| Model lists | The Claude CLI's seed list in Settings | verified; the Anthropic, OpenAI-compatible and ChatGPT model lists and a real `claude --effort` call were not run (no keys, no sign-in in the isolated server) |

## 2026-12-11 (macOS, Chrome, an isolated server and scratch library)

| Area | How it was checked | Result |
| --- | --- | --- |
| Kept explanations | A custom CLI connection with a fake command that prints a fixed answer: explain a selection (kept with connection and model, dotted underline, listed in the Highlights panel), click the underline (saved answer and date, no AI call), "explain again" (replaced, not added), the same passage again (saved answer, no new record), a captured region (kept as page + rectangle, no image), delete from the panel (card closed), panel items jump to the passage (flashed) and to the region's page | verified; no real AI connection was used |

## 2026-12-01 (macOS, built-in browser of the desktop app, a scratch library)

| Area | How it was checked | Result |
| --- | --- | --- |
| Jev decisions (OpenRouter Decisions API, `~typesafe/jev-latest`) | Request and answer shapes checked against OpenRouter's current docs; real `same_paper` (same work 0.98, different work 0.04) and `route` (light / strong) calls, under 1 s each | verified |
| Jev in the resolver | Grey-zone titles against live dblp with Jev on. Through the app (PDF upload, re-lookup) with the threshold lowered to 0.75 to reach the accept branch: accepted once (`bib.json` on disk has nothing from Jev; `jev_p` is kept only on `bib.candidate`), left as a candidate otherwise; a rejected candidate (0.23) accepted by hand | verified. Jev's score for the same pair varied between calls (0.64 to 0.77), so a pair near the threshold can go either way; one of six uploads came back with no candidate at all, cause not found |
| Jev chat routing | Chat with routing on: an easy question went to the light connection, a hard one to the strong one, the status line said so, `routed` was saved, the panel named "Jev: light" | verified |
| Jev failures | An unknown model made the verifier return 0 silently and the chat router switch silently | fixed: both now say Jev could not be asked; Jev also uses the OpenRouter connection's key when it has none of its own |
| ChatGPT refresh | A call inside the refresh window: refresh token rotated, new expiry, file still 0600, next call answered | verified |
| Claude CLI streaming | `claude -p --output-format stream-json`: 25 incremental deltas, first after about 4 s | verified |
| OpenAI-compatible connection | OpenRouter (`typesafe/jev-router`) streamed | verified |
| Custom CLI connection | `claude -p` as a custom command; a missing and a failing command show their reason | verified |
| Bibliography | 21 imports: arXiv ids that became ICCV/NeurIPS/ICLR/CVPR/ICML/NAACL papers, a recent arXiv-only paper, a journal DOI, an LNCS chapter, a book chapter outside dblp, two theses, a PDF URL, 12 in a row. No dblp rate limiting seen | verified |
| Theses | Crossref theses came out as `@misc` with no year and no school | fixed: `@phdthesis` / `@mastersthesis` with school and the approval year; `@misc` with "Thesis, school" when the degree is not stated |
| Duplicates | The same paper imported by DOI and then by arXiv id became two papers | fixed: the new copy is merged into the existing paper (its key kept, the arXiv id and PDF added) |
| Citation cards | Author-year references with given names (ICML style), accents split from their letter, or initials without dots got a publisher or "doi:" as the title, so lookup failed | fixed: those 5 references in BatchNorm now resolve; title guesses for 914 references in 15 other papers unchanged |
| Page text for the AI | Two-column papers: the text sent to the AI ran the two columns together line by line (41% of paragraphs intact) | fixed: the PDF's reading order (99% intact on 15 LaTeX-made papers; PDFs from Word or scanners not measured); cached text is extracted again |
| Reader AI (Claude CLI) | 3-line and detailed summaries, explain, chat with a quote and a follow-up (all with page citations), highlights (14 kept after the fix, 1 before), equation and region capture to LaTeX | verified |
| Reader AI (ChatGPT, the default) | 3-line summary, explain, explain of a captured image, equation to LaTeX through `codex-light` (`@light`, 2 s) | verified |
| Reader screen | Selection menu and explain card, citation card and link preview, equation button and LaTeX dialog, region capture menu, BibTeX panel (key rename kept through a re-lookup), outline (jumps to the section), zoom, chat from the panel | verified |
| Library and bibliography actions | PDF upload, manual BibTeX paste (a later "다시 찾기" replaces it on purpose and keeps it in the history), upgrade check for one paper and for all, manual highlights saved, adding a reference from its citation card, attaching a PDF (a non-PDF is refused) | verified |
| Crossref title search | A Crossref failure during the title search ended as a plain "not found" | fixed: the reason is shown |
| Copy | The built-in browser blocks the clipboard; the fallback dialog with the text selected appeared | verified (direct copy not checked: see below) |
| Library screen | Search, trash / restore / undo / delete for good, folders (create, drag papers in, rename, subfolder, delete), `.bib` per folder | verified |
| Library list | After a delete and a quick switch to another view, the list could show the previous view's papers | fixed |
| Settings | Saving, BibTeX preset change, keys masked in the API; the AI connections screen (readiness per connection, 테스트) | verified |
| Connection test | 테스트 showed an empty answer from a routed model (OpenRouter `typesafe/jev-router`, once in three) as a success | fixed: an empty answer is a failed test, and the test leaves room for reasoning models to answer |
| Server access | `--host` without a token refused; with `--token`: 401 without or with a wrong token, header and `?token=` accepted, the UI opens papers; a foreign Host header gets 403 | verified; `/?token=` links now also log the browser in and leave the address bar |
| MCP | A real Claude Code client over stdio: all 16 tools called and answered; a request to change a key was refused | verified |

## 2026-12-01, bibliography structure for 0.2.0

| Area | How it was checked | Result |
| --- | --- | --- |
| Venue series from dblp | Live records with their series for CVPR, NeurIPS (NIPS era), NAACL, a journal, a CVPR workshop, ACL Findings, MICCAI in LNCS and ICLR under a CoRR key (recorded in `tests/fixtures/dblp_series_live.json`); re-lookups of five papers in a scratch library | verified: workshops and Findings keep their own name; "full" uses dblp's current series name where it records no former one |
| Venue, author and arXiv options | Switched in the settings screen and saved: entries re-rendered at once (`booktitle = {CVPR}`), the key unchanged; the arXiv option on a published paper wrote `note = {arXiv:1706.03762}` / the `eprint` fields | verified |
| Field corrections | Corrected the venue of a paper in the bibliography panel, saw the source value under it, took it back | verified |
| dblp vs Crossref | Re-lookups: no differences on these papers; an arXiv DOI (VGG) is not compared | verified (a difference itself only in tests) |

## 2026-12-01, desktop app dev build (macOS on Apple silicon, unsigned, launched with `open`)

| Area | How it was checked | Result |
| --- | --- | --- |
| Start | Opened `Snowlit.app` with the owner's normal config: it started its server on 8765 and showed the library (15 papers), PDF reading and the bibliography panel | verified; healthy 1.8–4.5 s after `open` (the very first launch of a new build takes longer while macOS scans it) |
| Stop | Quit from the menu, closed the window, and `kill -9` on the app | verified: the server it started was gone after 0.9 s, after the window closed, and 0.35 s after the kill |
| Reuse | `snowlit` already running on the port, then the app opened | verified: no second server, the app showed it, and quitting the app left it running |
| Port in use | Another program on the port | verified: the splash page says so, with the config file's path |
| PATH | Launched with `env -i open` (the app gets Finder's `PATH=/usr/bin:/bin:/usr/sbin:/sbin`) | verified: the server still finds `claude` in `~/.local/bin` (login-shell PATH) |
| Error pages | Server missing from the bundle; a server that exits at once | verified: each page says why, the second names the log file |
| Development run | `npm run dev` with the packaged server and with `SNOWLIT_DESKTOP_PYTHON` | verified |
| PDF dropped on the window | A one-page throwaway PDF dragged from Finder onto the library | verified: imported as a new unresolved paper (then trashed). Dropping a PDF already in the library shows no notice: the upload path doesn't report `duplicate` as the import path does (small gap, left for later) |
| ChatGPT sign-in from the app | "다른 계정으로 로그인" | verified: the sign-in page opened in the default browser (Chromium-based), the app showed the paste-the-redirect step, 취소 went back to the signed-in state; no popup blocked, the account unchanged |
| HTTPS from the packaged server | 테스트 on the ChatGPT (codex) connection | verified: "OK" in 2.4 s (certificates bundled) |
| Extension against the app's server | Replayed with curl on port 8765: CORS preflight from a `chrome-extension://` origin, `GET /api/folders`, `POST /api/import` of an arXiv URL already in the library; an unrelated origin; the page the extension opens (`http://localhost:8765/#/paper/<id>`) in a browser tab | verified: preflight allows POST with `content-type` and `x-snowlit-token`; 200 with the allow-origin header; `duplicate: true` with no library change; no allow-origin header for other origins; the same UI in the tab |
| Extension popup against the app's server | The real `extension/` in Playwright's Chromium (headless, throwaway profile, same extension ID as the owner's install); popup opened over an arXiv tab, its button clicked via CDP; the running app's server on 8765 | verified: the popup shows the tab's URL and the folders; "가져와서 열기" on arXiv 2112.10752 imported it (dblp CVPR 2022, `rombach2022highresolution`), opened `http://localhost:8765/#/paper/<id>` in a new tab, library 15 → 16; an arXiv URL already in the library (1706.03762) opened the existing paper |
| Browser features in the webview | `.bib` export (saved to Downloads, shown in Finder), "BibTeX 복사" (direct copy, no fallback dialog), PDF upload (native Open panel), a `target="_blank"` link (handed to the default browser, the app stays on the page) | verified |
| Idle cost | 120 s of accumulated CPU time, after 45 s of rest: app + server + WebKit helpers | 0.4–0.7 % CPU with the window visible, 0.3 % hidden; the server 0.00 % (it no longer wakes every 0.1 s); memory footprint about 250 MB in all |

## 2026-12-01, Windows and Linux (a real Windows PC and CI)

The packaged app on all three systems runs `desktop/scripts/smoke_app.py`: install like a user, start the app with a
scratch config and library, import arXiv 1706.03762 through the app's server (network, TLS, PyMuPDF and dblp inside
the bundle), read page 1, export BibTeX, capture the screen, force-quit the app and check that the server ends too.

| Area | How it was checked | Result |
| --- | --- | --- |
| Backend tests on a real Windows PC | Windows 11, Korean (code page 949), Python 3.12 in a venv, over SSH | fixed: files opened without an encoding read as cp949 (the ChatGPT token file, tests' fixtures); a custom CLI path lost its backslashes; a `.cmd` CLI (npm's `claude.cmd`) kept running after an error and its folder could not be removed; CRLF in CLI output; a 0.0 s first token reported as none. Now 221 passed, 4 skipped (macOS/Linux-only). CI fails on any text file opened without an encoding |
| Desktop app on a real Windows PC | The CI installer (NSIS, 35 MB, per user, no admin) installed silently, run in the signed-in desktop session (not elevated) | verified: installed in 4 s, Start menu entry, server up in 2.6 s, paper imported (dblp NeurIPS 2017, `vaswani2017attention`), window drawn, server ended with the app; uninstall removed the app and the shortcut (the WebView2 data folder in `%LOCALAPPDATA%` stays, as with other apps) |
| Windows server bundle | CI build with Python 3.15 | fixed: cryptography's stable-ABI module needs `python3t.dll`, which PyInstaller missed; the spec now loads it and bundles the files Windows actually used |
| Desktop app on Linux | CI, Ubuntu 22.04 under Xvfb: the `.deb` installed with apt, and the AppImage | verified: both run, import, draw (screenshots with CJK fonts installed) and end with the server. Without CJK fonts the Korean UI shows boxes: the app uses the system's fonts |
| Desktop app on macOS | CI, macOS on Apple silicon: the unsigned `.app` | verified: same checks (no screenshot: the runner has no screen-capture permission) |

## 2026-12-01, desktop app updates and signed release builds

| Area | How it was checked | Result |
| --- | --- | --- |
| Update on macOS | This Mac: a 0.1.0 build and a 0.1.1 build signed with a throwaway updater key, latest.json on a local server (`SNOWLIT_UPDATE_URL`) | verified: the notice came after the background download, "다시 시작" replaced the app and restarted it with a new server, Settings showed "지금 버전 0.1.1 · 최신 버전이에요"; an update signed with another key was not downloaded and the app stayed as it was (a "check now" then said nothing: fixed, it now shows why) |
| Update on Windows | The owner's Windows PC, the CI installers from `update-test.yml`, the app run in the desktop session and the notice clicked through UI Automation | verified: notice after 4 s, the NSIS installer ran (passive), the new version started with its server; uninstalled afterwards |
| Update on Linux | CI (`update-test.yml`), the AppImage under Xvfb | verified: the AppImage on disk became the new one and the new app answered |
| Signed release build | `release.yml` by hand on the branch, with the Developer ID, notarization and updater secrets | verified: every server file and the app signed (hardened runtime), notarized (`Accepted`), stapled, `spctl`: `Notarized Developer ID`; Windows and Linux update files signed; latest.json and SHA256SUMS made. A Linux AppImage build once failed downloading a Tauri asset (hash mismatch) and passed on a re-run |
| The release files on this Mac | The dry run's files downloaded; the disk image marked as downloaded (quarantine) | verified: SHA256SUMS matches every file; the disk image and the app inside are `accepted`, `Notarized Developer ID` (team 2XNAQ89K9N), stapled; identifier `com.leejaein.Snowlit`, macOS 14.0 minimum; the three update files' signatures verify against the public key in `tauri.conf.json` |

## 2026-12-01, settings and secrets in the OS's places (24)

| Area | How it was checked | Result |
| --- | --- | --- |
| macOS Keychain | This Mac, a scratch config, `SNOWLIT_SECRET_STORE=keyring`: a 2600-character value, a connection's API key saved through `config.save()`, then the connection removed | fixed: the Keychain drops a NUL character, so the marker of a value stored in parts lost its NUL (now plain text); then verified: round trip, no key in config.json (`store:` reference), the key gone with its connection |
| macOS packaged server | The PyInstaller server, `PUT /api/settings` with an API key | verified: masked in the reply, `store:` in config.json, the item in the Keychain (`security find-generic-password`), removed with its connection |
| Windows Credential Manager | The owner's Windows PC, desktop session | verified: keyring's Windows backend, a 3000-character value split and joined, a connection's key stored and removed; config folder `%APPDATA%\Snowlit`; tests 227 passed, 4 skipped |
| Linux | CI only: no Secret Service on the runner | the file fallback (`secrets.json`, 0600) is what CI exercises; a desktop session with GNOME Keyring or KWallet was not tried |

## Not verified yet

- Anthropic API and OpenAI API connections: no API key on the test machine.
- Jev's accept branch at the default threshold (0.9): no live pair scored that high in a grey-zone case.
- ChatGPT sign-out revocation and a fresh sign-in: they sign the owner out, so the owner runs them.
- The extension's right-click menu (import a link) and its `Alt+Shift+F` shortcut: a real toolbar or
  context-menu click can't be automated here.
- Direct copy to the clipboard in Chrome (the built-in browser always falls back; the desktop app copies directly).
- Windows and Linux by hand beyond the smoke test: PDF upload dialog, downloads, links and the ChatGPT sign-in in
  WebView2 and WebKitGTK; a Linux desktop session (Wayland, GNOME/KDE) rather than Xvfb.
- The signed disk image opened on another Mac (Gatekeeper on a first download).
- A real update from one published release to the next (the first is 0.2.0 to 0.2.1).

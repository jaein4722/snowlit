# Feature parity with Moonlight (surveyed 2026-11-30)

Goal: give Snowlit most of Moonlight's features, and on top of that make document information management stronger for BibTeX users.

Sources are Moonlight's homepage, pricing page, blog, Chrome Web Store listing and its own guide PDF (themoonlight.io). The help center needs a login, so it was not checked; some items (⚠) were confirmed only from UI strings found in the homepage. Features are built to work similarly, but Moonlight's code, design sources and branding are not used.

Legend: ✅ have · 🟡 partial · ❌ missing · 🚫 marked "out of scope" in ROADMAP

## 1. Reading screen

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| The extension becomes Chrome's default PDF viewer and opens papers straight in the Moonlight screen | The extension only does "가져와서 열기" (import and open) | 🟡 | Detecting PDF tabs and showing an "Open in Snowlit" banner is realistic |
| Local PDFs (file URL permission) | Upload, drag and drop | 🟡 | ROADMAP #19 |
| AI-generated outline for papers without one | PDF outline panel | 🟡 | Generation for PDFs without an outline remains |
| Hover previews for section, figure, table and reference links in the text | Have | ✅ | Figures show the whole figure above the caption |
| Explanations of external links | None | ❌ | Low priority |
| Paper info header (authors, abstract, citation count) | Title, authors, venue | 🟡 | Citation count via Semantic Scholar/OpenAlex |
| Activity panel (highlights, explanations, notes, saved citations) | 하이라이트 (highlights) tab | 🟡 | Also collect explanations and chat history |

## 2. Summaries

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| Keyword glossary (term explanations) | None | ❌ | Generate together with the summary and cache. Can also become tags |
| 3-line summary / full summary | 3-line / detailed summary | ✅ | |
| Method summary (half a page) | Part of the detailed summary | 🟡 | |

## 3. Explain and translate

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| Explain a selected sentence + follow-up questions | Explanation card; questions go to chat | ✅ | |
| Automatic detection of figures, tables and equations (box on hover) + explanation | Capture by dragging with ⬚ 영역 (region capture) | 🟡 | Start auto-detection from PDF image objects and caption positions |
| Cmd/Ctrl+drag region capture | ⬚ button | 🟡 | ROADMAP #15 |
| Copy equation as LaTeX (fx button) | Hover an equation → fx → LaTeX preview, edit, copy; equations it cannot find go through ⬚ 영역 | ✅ | Located by math fonts (no AI). Scanned PDFs and Word equations go through ⬚ 영역 |
| Infographic explanations (image generation) | None | 🚫 | Out of scope in ROADMAP |
| Selection translation / page translation | Selection translations kept as notes (underlined); paragraph translation on hover; whole paper to translation.md | ✅ | Snowlit's own approach (docs/DESIGN.md) |
| Layout-preserving translation (paragraph by paragraph next to the original) | Translation drawn in place over each paragraph on the same page (hold Alt for the original) | ✅ | Same page instead of a second copy; reuses the cached paragraph translations |

## 4. Chat

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| Chat about a selection / about the whole paper | 질문 (Q&A) tab (attach quotes, [p.N]) | ✅ | |
| Suggested questions | None | ❌ | Cheap if generated together with the summary |
| Model choice during a conversation | Per-feature assignment + Jev auto-assignment | 🟡 | Add a model picker next to the chat input |
| Quizzes | None | 🚫 | Out of scope: owner decided it is not useful |

## 5. Highlights, notes, stats

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| AI auto-highlights | Have (sentences not found in the text are dropped) | ✅ | |
| Color highlights | 4 colors | ✅ | |
| Margin notes (right-click → note) | A note per highlight | 🟡 | Show notes over the text |
| Per-paper notes | None | ❌ | ROADMAP #17 (Markdown) |
| Reading streaks, dashboard, rankings | None | 🚫 | Out of scope |

## 6. Citations and references (closest to BibTeX)

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| Smart citations: click `[12]` in the text → card (title, authors, abstract) | Citation card: verified bibliography, BibTeX 복사 (Copy BibTeX), 라이브러리에 추가 (add to library) | ✅ | No abstract or citation count yet |
| BibTeX on citation cards, "Keep It" → bulk .bib export | Citation card copies BibTeX and adds the cited paper to the library; the library export makes the .bib | 🟡 | Bulk "keep" list not yet; add to library + folder export works |
| Current paper's BibTeX | Generated in one format from verified sources (DBLP, Crossref, arXiv), status badge, swap to the published version, pinned key | ✅+ | Stronger than Moonlight |
| APA, Vancouver, Harvard, DOI copy ⚠ | None | ❌ | CSL styles. Listed under limitations in README |

## 7. Discovery and recommendations

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| Folder-based paper recommendations (Scholar Deep Search) | None | ❌ | Semantic Scholar recommendations API |
| Conference collection pages, public review pages | None | 🚫 | Features that need a hosted service |

## 8. Library

| Moonlight | Snowlit now | Status | Notes |
|---|---|---|---|
| Bookmarks, automatic metadata | Import + verified bibliography | ✅ | |
| Subfolders, sorting | Subfolders, drag to organize | ✅ | |
| Table view (choose columns: citation count, rating, tags, 3-line summary, etc.) ⚠ | List | 🟡 | |
| Tags, AI keywords → tags ⚠ | Field only | ❌ | ROADMAP #18 |
| Star ratings ⚠ | None | ❌ | |
| Recently opened papers ⚠ | None | ❌ | |
| Trash (restore within 30 days) ⚠ | Trash with restore and an undo after delete | ✅ | Selecting several papers at once is planned for 0.3.0 |
| PDF ZIP export ⚠ | None | ❌ | |
| Zotero import ⚠ | None | ❌ | Together with .bib import (#14) |

## 9. Sharing, teams, platforms

| Moonlight | Status | Notes |
|---|---|---|
| Share links with highlights, team plans | 🚫 | Out of scope for a local app |
| iOS and Android apps | 🚫 | Mobile is covered by a home server + browser |
| UI in 8 languages | 🟡 | Snowlit has a Korean UI. Answer and translation languages are configurable |

## 10. Snowlit's own strengths (keep these)

- Bibliographic data: consistently formatted BibTeX generated from verified sources (no LLM), status badges, preprint → published version swap, choice of conference/journal version, pinned citation keys and rename history
- Uses my own AI as is: ChatGPT plan, Claude CLI, API keys, local models. Assigned differently per feature
- Data sits in my folder as plain files (JSON + PDF), so it syncs through Drive or Dropbox

## Proposed: next steps

1. ~~**Smart citations + citation card → add to library**~~ (#21, done). The same feature as in Moonlight, and the one that shows Snowlit's BibTeX strength best.
2. **Library management bundle**: tag UI (#18), trash, table view and sorting, recently opened papers, .bib/Zotero import (#14).
3. **Reading-aid bundle**: ~~link previews~~ (#22, done), ~~outline~~ (PDF outline, done), keyword glossary + suggested questions (generated in one pass with the summary), Cmd/Ctrl+drag (#15).
4. ~~Copy equation as LaTeX~~ (#16, fx button done), automatic figure and table detection.
5. **Citation styles** (CSL: APA etc.) and layout-preserving translation.

Where Snowlit can go further than Moonlight on BibTeX:
- Scan a `.tex` and find keys used in `\cite{}` that are missing from the library or have changed
- Export each folder's `.bib` automatically to a chosen file path (an Overleaf Git repository, etc.)
- Detect duplicate papers (same DOI/arXiv, preprint and published version)
- See the result of the required-field check per entry type at a glance in the list

## To decide

Some features on ROADMAP's "out of scope" list exist in Moonlight: infographics, share links, reading streaks, team plans, mobile apps. If the goal is nearly the same feature set as Moonlight, we need to decide which of these to bring back. The proposal is to keep share links, teams and mobile out (they don't fit a local app) and to reconsider infographics as an optional feature that is on only when an image-generation model is connected.

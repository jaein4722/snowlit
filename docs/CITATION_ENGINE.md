# Snowlit — Citation Engine: research findings and development handoff

- Date: 2026-11-30
- Status: pre-development design draft (v0.1, candidate spec)
- Audience: Snowlit development agent
- Scope: source-backed BibTeX lookup, normalization and copy inside the PDF Reader
- Labels: **Decided** marks the product owner's requirements, **Proposed** an implementation policy derived from the research, and **Needs verification** an item that needs real testing or further checking. These three labels are used consistently throughout this document.

## Implementation status and corrections (2026-11-30, found during development)

This document is the product owner's design draft, and its body is left as written. Facts and decisions found during development are collected here.

**Corrections**
- §3.2's `dblp.org/search/publ/api` and `dblp.org/rec/<key>.bib` return an anti-bot page (HTTP 202, HTML) to programmatic requests. Lookups go through the **SPARQL service (`sparql.dblp.org`)** that dblp offers for programs. Bot checks are never solved or bypassed.
- The OpenReview API (`api.openreview.net`, `api2.openreview.net`) also returns `403 ChallengeRequiredError`. ICLR published versions are identified through dblp SPARQL.
- Author names in dblp SPARQL are single strings with no family/given split (`signatureDblpName`). Structured names (given/family) exist only in Crossref.
- arXiv records are built from the arXiv API, not from `arxiv.org/bibtex`. The year is the first-release date (no §2.3 2023 problem).

**Decisions (owner)**
- Output presets: Compact / Standard (default) / Extended **+ Custom** (fields chosen by the user).
- Where a standard exists, follow it; where none exists, define a Snowlit rule and write it down in this document.
  - arXiv: the official arXiv fields (`eprint`/`archivePrefix`/`primaryClass`) **+ `howpublished = {arXiv preprint arXiv:ID}`**. Compiling showed that the classic styles do not print `eprint`, so with the official form alone the arXiv number never appeared in the references (0 times in all 5 styles). With `howpublished` added it is printed exactly once, with no duplication (the §7.3 proposal was right).
  - Non-ASCII characters: converted to standard Classic BibTeX notation (`{\"a}`, `{\'e}`, `{\ss}`, etc.). Characters that cannot be represented are left as they are, with a warning.
  - Field order: the §7.6 order (title, author, booktitle/journal, year, pages, volume, number, doi, url, …).

**Implemented**
- Presets Compact / Standard (default) / Extended / Custom, §7.6 field order, the same values in every preset. Rules (defined by Snowlit):
  - Compact: title, author, booktitle/journal, year, pages, volume/number, arXiv identifier. If the venue + pages/volume does not pin the paper down, add the DOI (or the URL if there is none).
  - Standard: Compact + DOI; the official URL if there is no DOI; series + volume if there is a series (LNCS etc.); publisher for books and chapters.
  - Extended: every verified field (URL, publisher, series, editor, ISBN). Being identical to Standard when there is no extra data is normal.
  - Custom: required fields + the groups the user picks (pages, volume/number, DOI, URL, series, publisher, editor, ISBN).
- Non-ASCII → Classic BibTeX accents (`{\"a}`, `{\'e}`, `{\c{c}}`, `{\ss}`…); characters that cannot be converted are left as they are and added to a warning list. Identifier fields (DOI/URL/eprint) are not converted or escaped.
- **BibTeX 복사** (Copy BibTeX) in the reader toolbar + preset choice (remembered per browser). `bib.txt?preset=` renders without saving.
- The same-paper decision compares author lists (first author matches + at least half of the shorter list in common). Without author data, a candidate is auto-selected only when all tied candidates have the same first author.
- Providers: dblp (SPARQL: DOI → exact title → all words → prefix search), Crossref (DOI), arXiv API. A source failure is recorded in `lookup_error` and kept distinct from "not found". During an outage a published version is not downgraded to a preprint.
- Same-paper decision: title similarity (0.93 / grey zone 0.75, needs calibration) + author-list comparison. The conference version is preferred; other published versions go to `alternates`.
- The record and its source are stored (`bib.record`), citation keys are pinned, manually pasted entries are kept as pasted.
- Tests with recorded real responses (`backend/tests/fixtures/bib_live.json`).

**Verification (2026-11-30)**
- Compile matrix: 4 presets × 5 styles (plain, unsrt, plainnat, abbrvnat, IEEEtran; TeX Live 2026, pdfLaTeX + T1) = 20 runs, 9 entries (NeurIPS, ICLR, CVPR, ECCV/LNCS, TPAMI, Crossref journal, arXiv, accents and Vietnamese names, broken braces + acronyms). All compiled; 0 BibTeX warnings, 0 errors; accents (including Vietnamese double accents), acronym protection and arXiv numbers checked in the PDF text and images.
- Conference-specific `.bst` files (CVPR `ieee_fullname`, ACL `acl_natbib`, ICML) are not verified yet (the templates need to be downloaded).
- 11 findings from an independent code review fixed: LaTeX conversion corrupting display names and citation keys (García → garca, author mismatch on re-lookup), author comparison failing on repeated family names (Kim, Lee), the order of double accents, decomposed characters and below-accents, warnings for unconvertible characters, acronym protection for accented capitals, LNCS volume/series pairing, Compact's identifier and `@book` publisher, broken braces, settings migration. Each has a regression test.
- Snowlit rule added: below-accents (`\d`, `\c`, `\b`, `\k`) go outermost (`{\d{\u{a}}}`) — in the reverse order pdfLaTeX detaches the upper accent. Characters with no Classic BibTeX notation (`Đ`, CJK, etc.) are left as they are, with a warning in the 서지 (bibliography) tab.

**House style options (2026-12-01, owner: implement several styles, choose one default)**
- Venue (`bib_venue`): **dblp** (as dblp gives it: the proceedings title with place and date; journals in ISO 4
  form; the 0.1 output and still the default), **full** (the venue's name with its acronym, as dblp names the
  venue series: `IEEE/CVF Conference on Computer Vision and Pattern Recognition (CVPR)`, journals by full name),
  **short** (dblp's own label for the paper's venue: `CVPR`, `CVPR Workshops`, `NIPS`, `Medical Image Anal.`).
  No venue table is kept: dblp's series data (`publishedInStream`: title, former titles, ISO 4) is the
  source, fetched with each record and stored in `record.venue_series`.
  - The series name is used only when the paper's own venue label matches the series acronym or a former one
    (`NIPS` matches the former "Conference on Neural Information Processing Systems (NIPS)", so 2017 papers get
    that year's name). dblp files workshop and Findings papers under the main conference's series; their label
    ("CVPR Workshops", "ACL (Findings)") doesn't match, so they keep the proceedings title in "full".
  - dblp keeps former names only for some venues: "full" writes CVPR 2016 as "IEEE/CVF Conference …", the
    current name. "Proceedings of the …" is never added (it would be a synthesized name, §7.5).
  - Records from Crossref or arXiv, and dblp records fetched before 0.2.0, have no series data and keep their venue
    in every style (a re-lookup fetches it). A user's correction of the venue is written as typed.
- Authors (`bib_authors`): **first_last** (default, as the sources give them) or **last_first**, applied only to
  names the source split (Crossref `given`/`family`); dblp and arXiv names are one string each and stay as they are
  (BibTeX splits "First von Last" itself, so rewriting them would add no information and risk errors).
- A published paper's arXiv id (`bib_arxiv`): **none** (default), **eprint** (`eprint`/`archivePrefix`/
  `primaryClass`, printed by biblatex, ignored by classic styles), **note** (`note = {arXiv:ID}`, printed by all).
- The key never changes with the style; pasted entries are never re-rendered.

**Corrections and versions (bib.json version 2)**
- `overrides`: fields the user corrected in the bibliography panel (title, authors, venue, year, pages, volume,
  number, publisher, series, note; never identifiers), each with the value it replaced. Rendered on top of the
  record, which stays as fetched. On a re-lookup a correction stays; it is dropped when the source now gives the
  same value, and flagged (`source_changed`) when the source changed the value the user had corrected.
- `versions`: other versions of the same work, today the arXiv record of a published paper (kept on upgrade, and
  on an arXiv import that resolves to the published version).
- Checks: a title match whose DOI or arXiv id contradicts the paper's own is not taken (left as a candidate, the
  paper's own DOI record is used); a DOI read from page 1 is used only if its record's title is on page 1;
  for a dblp entry, Crossref's year/pages/volume/number are compared and differences shown (`source_diff`, not
  written into the entry; venue names are not compared, the two always word them differently).

**Published version beyond dblp (bib.json version 3, 0.3.0; §5)**
- "Check for a published version" asks three sources and keeps the answer in `bib.json` `published`: `status`,
  `stage`, `target` (what to switch to), `checked_at` and `sources` (each source's answer — found / none /
  failed — with its time, the identifier or text it gave, and for a DOI whether its record agrees).
  - dblp: the existing title + author match (title >= 0.93; the optional verifier still decides the grey zone).
  - arXiv API: the authors' `doi` (not arXiv's own 10.48550 DOI), `journal_ref`, and a `comment` that says
    "accepted", "to appear", "in press", "forthcoming" or "camera-ready". Written by the authors, not checked by
    arXiv: evidence only, never written into a record.
  - Crossref: works whose `relation.has-preprint` (or `has-manuscript`) names this paper's arXiv DOI
    (`filter=relation.object:10.48550/arXiv.<id>`, both spellings), and `is-preprint-of` / `is-manuscript-of`
    of a preprint that has its own Crossref DOI. Relations are registered by some publishers only: a found
    relation supports, a missing one means nothing.
  - Every DOI a source names is checked against its own Crossref record: a published type (journal / proceedings
    article, chapter, book, report), title >= 0.93 and the same first author (or one of our first two).
- Status (Snowlit rule): **confirmed** = a dblp match, or the arXiv DOI whose record passed that check;
  **candidate** = anything else found (journal_ref or "accepted" alone, a DOI whose record disagrees or could not
  be fetched, a Crossref relation on its own); **not found** = every source asked answered and none knew one;
  **lookup failed** = nothing found and at least one source could not be asked (`SourceUnavailable`, with why).
- Stage: **vor** (version of record) when the target is a dblp record or a DOI that passed the check;
  **accepted** (accepted manuscript) when a source only says it was accepted; empty when the sources don't say.
  A collaboration name on arXiv against a person on Crossref (ATLAS) fails the first-author check: candidate.
- A check in which a source could not be asked never replaces a stronger earlier answer (it is kept, with the
  new results on top and `rechecked_at`). A dblp target carries no DOI found elsewhere: nothing shows that
  DOI is that record's (a conference paper and its journal extension).
- A grey-zone dblp match accepted by the optional verifier (decision API) counts as accepted, as it does in a
  lookup, so the status is confirmed; its evidence says so (`kind: dblp_verified`, the API and model, the
  probability) and the panel shows it was the decision model, not a code match.
- Pacing (principle 9, `bib/pacing.py`): one pacer per service for the whole process. arXiv: at most one API
  request every 3 s; "check all" asks arXiv once for every preprint (`id_list` with up to 50 ids per request).
  Crossref: sequential requests with a 0.25 s gap. dblp (SPARQL): one query a second (dblp says the service is
  rate limited and asks programs not to overload it, but publishes no number), at most 20 queries per lookup
  (an arXiv import sends 3: the title search, the author lists of its strong hits and the record in one query; 4 to 5 with a verifier; nothing is asked twice in one lookup; past 20 it stops with a note), and 10 s per query, after which the lookup moves on
  with "couldn't ask" (one record query took over 30 s live). The User-Agent names Snowlit, its version and its project
  page, never a person.
- Known gap: a preprint with its own Crossref DOI (bioRxiv, SSRN, Research Square: Crossref type
  `posted-content`) is resolved as a `doi` entry and not flagged as a preprint, so "check for a published version"
  is not offered for it, though the check reads `is-preprint-of` when it is run (tested at resolver level).
  Flagging those entries as preprints changes stored data; left for a later decision.
- Nothing switches by itself. "Use this version" fetches the stored target again (dblp record, or the DOI's
  Crossref record), keeps the key, moves the preprint to `history` and `versions`, and sets `published` to
  confirmed with the entry's own record first and the earlier evidence kept.

**Importing an existing .bib (0.3.0, roadmap 14; `bib/bib_import.py`, `service.preview_bib_import` / `apply_bib_import`)**
- Reading: every `@` block of the file becomes a row of the preview, in order; a block that can't be read
  (unbalanced braces, no key, no fields, or values that would expand too far) is a row too, never dropped. `@string` macros are expanded (for blocks
  after their definition, as BibTeX does) and `#` concatenation joined; the month macros (`jan`…`dec`) are kept
  as written; an undefined macro is reported, not guessed. Expansion is bounded: one value at most 100,000
  characters, and a file may add at most ten times its own length (at least 2,000,000 characters) through
  macros and inherited fields; an entry past either
  is unreadable ("too long"), so a small file can't grow without end (`@string{a = a # a}` repeated). `crossref`
  children inherit the fields they lack from the parent (a parent's `title` becomes the child's `booktitle`), but
  only fields that describe the container (booktitle, editor, publisher, year, month, address, series, volume,
  number, organization …; `bib_import.CONTAINER_FIELDS`): never the parent's identifiers (doi, url, eprint,
  isbn …), author, pages or note, which name the volume, not the paper. An entry another names in `crossref` is a
  "parent" row, skipped by default. `@comment`, `@preamble` and lines commented out with `%` are not imported.
  The entry's text is kept byte for byte (keys, custom fields, case braces, LaTeX escapes).
- Matching (code only): an entry is in the library when its DOI (the `doi` field or a doi.org link), its arXiv
  id, or its title (>= 0.93, same normalisation as the resolver, and authors that don't differ by
  `resolver.author_check` when both sides name them) matches a paper. The arXiv id is read only where a field says arXiv: `eprint` (with
  `archivePrefix`/`eprinttype` arXiv or none), an arxiv.org link, "arXiv:ID" / "arXiv preprint arXiv:ID",
  dblp's `journal = {CoRR}` + `volume = {abs/ID}`, or arXiv's DOI; never a number pattern elsewhere (an ACM
  DOI holds one). A title in the grey zone (0.75–0.93), or the same title by other people, is a conflict for the
  user. Entries not in the library are looked up one after another with the resolver every import uses, without
  the optional decision model (a bulk import asks no model), paced: at least one second between entries
  (`pacing.BIB_IMPORT`), arXiv and Crossref on their own pacers. Every record must carry the entry's title (>= 0.93,
  or >= 0.75 when the entry's own DOI or arXiv id led to it, since a published version may reword the title)
  and be within two years of it; otherwise the row is "needs review" and kept as written by default (a mistyped
  DOI never puts another paper under the user's key). A record that contradicts the entry by the rule every
  lookup by title follows (`resolver.title_match_conflict`: another DOI or arXiv id than the entry's own, or
  authors that don't agree) is not offered at all: the row is "record contradicts your entry", with the reason,
  and the entry is kept as written. The paper's own identifiers and title are the entry's (`id_from: import`);
  a record's stay in `bib.record`. A key with characters
  Snowlit doesn't keep, and a `crossref` naming an entry the file lacks, are said in the preview. A record that is already in the library (same DOI, dblp record or arXiv id) makes the row "in the
  library". A source that couldn't be asked makes the row "lookup failed" with why, distinct from "not found".
- Applying (only what the preview found; the client sends the preview's id and choices, never records or text):
  - a found entry is rendered from its record in the house style, under the user's citation key; the user's
    own entry goes to `bib.history` with status `imported` (nothing is lost, custom fields included);
  - an entry no source had (or one the user chooses to keep) is stored as written, `status: manual`, never
    re-rendered, flagged in `meta.json` (`bib.imported`, with the lookup's outcome) until the user looks it up
    again. Snowlit rule: the stored copy is made self-contained, since a per-folder export carries no `@string`
    definitions or crossref parents: macro values are replaced by their text in braces, inherited fields are
    written in, the `crossref` field is dropped; every other byte is as written. Entries that BibTeX would
    reject for missing required fields are not stored as written;
  - keys: new papers keep the file's key by default (the `.tex` cites it). A key another paper already uses (a
    paper in the trash included: it can be restored with it) is a conflict, never given a suffix silently; the
    key is checked and written under the paper's lock and the key lock, so no other write can take it in between; the user skips the entry or takes a key from the pattern. A paper
    already in the library keeps its key; when the file uses another key, the report lists both and
    `rename_key()` runs only on the user's explicit choice. Two entries with the same key, or two that resolve to
    the same work, are conflicts (the later one is skipped by default).
  - a library paper moved to the trash after the preview is left alone and reported; a paper whose files a
    newer Snowlit wrote makes the library read-only, and nothing is written;
  - no PDFs are fetched unless the user asks ("fetch arXiv PDFs": paced like every arXiv request).
- Checking a `.tex` (`bib_import.cited_keys`, no network): keys from every `\...cite...` command (natbib,
  biblatex: `\citep`, `\citet*`, `\parencite`, `\textcite`, `\autocite`, `\footcite`, `\Citeauthor`, …) and
  `\nocite` (not `\nocite{*}`), with up to two optional arguments; `%` comments skipped. Each key is in the
  library, missing, or there under another key (a key the paper had before a rename, from `key_history`).
**Which record, and how it was matched (0.3.0; docs/BIB_GUARDRAILS.md 4.1.1)**
- Live probe of 2026-12-11 (`tests/fixtures/versions_live.json`): 1406.2661 (arXiv "Generative Adversarial
  Networks") resolves to CACM 2020 "Generative adversarial networks" (same title and authors): the exact title
  search succeeds, so NIPS 2014 "Generative Adversarial Nets" (similarity 0.926) is never fetched. 1701.07875
  "Wasserstein GAN" stays CoRR: ICML's "Wasserstein Generative Adversarial Networks" scores 0.52. 1312.6114 and
  1511.06434 are not a fault: dblp files ICLR 2014 / 2016 under `journals/corr/` keys typed Inproceedings, and
  they render as `@inproceedings` with the ICLR booktitle. Looking a paper up by its arXiv id alone used to drop
  arXiv's author list, so same-title papers by other people could be offered (fixed).
- Owner's decision: with the decision API off, this stays as it is. With a verifier configured, records by the
  same authors are collected too and every record considered is listed for the decision layer
  (`Resolver.considered`, `Resolver.settled`); thresholds stay code.
- `bib.json` `match` keeps how the entry's record was found, its similarity and author check, the verifier's
  answer if asked, and the other records considered with why each wasn't taken. The BibTeX panel shows it
  folded ("How this was matched").
- Which papers reach the grey zone (the verifier is asked): only when no dblp title is >= 0.93 with our
  authors and one is 0.75–0.93. An arXiv import almost never does: dblp's CoRR copy carries arXiv's title, so a
  strong match exists and grey-zone records are only listed (the four papers above ask it zero times). A title
  that is a little off does: a PDF upload whose extracted title differs, or a reference-list entry with a
  shortened title. Live, title only: "Faster R-CNN: Towards Real-Time Object Detection" (subtitle cut) scores
  0.755 against dblp's record and the verifier was asked; "Mask R-CNN for Instance Segmentation" put a 2024 ICDSP
  paper by other authors in the grey zone, and the verifier was asked about it. One word changed is not enough
  ("Deep Residual Learning in Image Recognition" scores 0.935, "Wasserstein Generative Adversarial Network"
  0.987).
- Fixed with that probe: a grey-zone record whose dblp author list differs from ours is a failed code check and
  is never shown to the verifier; the verifier is now shown dblp's author list of the record it is asked about.

**Remaining work (corresponds to §11 of this document)**
- Filling fields within the same published version (DOI → Crossref), marking retracted papers, `.bst` compile tests (CVPR `ieee_fullname`, ACL, ICML), regression corpus and threshold calibration (Jev scores vary by about ±0.07 between calls), review of TheRightBibTeX (after checking its license).

## 0. Key summary

Snowlit is not a reference manager but a **local-first PDF Reader for researchers**. It started from the idea of an experience similar to Moonlight, or a fork of it; originality of the product or of individual features is not the goal. Solving the problems the developer runs into while reading and writing papers comes first. Whether the actual Moonlight code was forked, and its license, were not checked in this document.

Even with existing PDF readers and Zotero, field order, author format, venue name, citation key and so on differ from one BibTeX entry to the next, so manual fixes are frequent; needed information is missing, or arXiv is cited instead of the published version. Snowlit fixes this.

**Target UX: open PDF → Copy BibTeX → paste it as is into the `.bib` on Overleaf.**

- Optimized for AI/Computer Science research first, without excluding other fields.
- Query several trusted scholarly databases and official proceedings, verify the same paper and the same published version, then fill in missing fields.
- Normalization and BibTeX output are done by deterministic code. No LLM generates or guesses bibliographic data.
- Jev (TypeSafe AI) is an optional connection that may only help rate existing candidates when rule-based matching is ambiguous. The core features must work fully without Jev.
- The output presets are **Compact / Standard / Extended**. Standard is proposed as the default. The three presets are equally accurate; they differ only in how detailed the included fields are.
- Where there is no single worldwide standard BibTeX format, Snowlit defines and documents its own rules. It does not claim they are an international standard.

Product message candidates: `Read. Copy. Cite.` / `Consistent, source-backed, Overleaf-ready BibTeX.`

## 1. Product scope and non-goals

| Feature | Role |
| --- | --- |
| PDF Reader | The core of the product. Fast, pleasant paper reading |
| Folder Management | Sorting and managing papers by folder |
| AI Assistant | Helps understanding while reading; independent of the Citation Engine |
| Citation Engine | Outputs accurate BibTeX in a consistent format, instantly |

Non-goals: replacing all of Zotero/Mendeley, an in-house paper search platform, citation graphs, model/dataset catalogs, an Overleaf plugin/account integration, an LLM that recommends related work automatically, checking whether a citing sentence supports the paper's claim. Per-folder `.bib` export is a candidate follow-up feature, not an MVP requirement.

AI/CS specialization focuses on database choice, a venue-name registry, published-version resolution and compatibility with official templates. The internal data model and Provider interface are designed to be field-neutral.

## 2. Findings: BibTeX practice in academia

### 2.1 There is no single correct BibTeX

BibTeX provides the structure of bibliographic data and the entry types; the sorting of the final References, author abbreviation, citation numbers and punctuation are decided by the LaTeX bibliography style (`.bst`). Venues generally do not enforce the field order or the citation key format used in the `.bib`.

The same paper is offered in different formats by DBLP, Crossref, Google Scholar and the official publisher. A published version and a preprint must be treated as different bibliographic records. Copying the official BibTeX as is does not guarantee consistency.

So Snowlit solves **factual accuracy of the data, verification of the same published version, and consistency of the output format** separately.

### 2.2 Venue guidelines and official templates

| Venue/ecosystem | Findings and how they apply |
| --- | --- |
| CVPR/ICCV | The CVPR 2026 guidelines recommend checking whether arXiv work was later published at a peer-reviewed venue and citing that version. Use the official template. |
| NeurIPS | Match the official template's bibliography style, but Snowlit does not enforce the final Reference rendering. |
| ICML | Use the official LaTeX style. The PMLR Proceedings are the published record. Keep verifiable publication data such as pages. |
| ICLR | Distinguish the official published version on public OpenReview from a mere submission. Test with the official template. |
| ACL/EMNLP/ARR | Accurate authors, title, year and identifiers; official sources first. Recommends checking automatically extracted results and avoiding generative AI for converting Reference formats. Cite the refereed publication that supersedes an earlier preprint, alongside it or instead of it. |

Official guidelines can change from year to year. The relevant parts of CVPR 2026 and ARR were rechecked on the date of writing. ICML's detailed camera-ready requirements, every venue's `.bst` file name/version and the output behaviour of the styles are to be rechecked during implementation. Rather than building per-venue output presets, prefer **common BibTeX data + the venue's official style**.

### 2.3 Year discrepancy in the official arXiv BibTeX (verified case)

On the date of writing, the response from `https://arxiv.org/bibtex/1706.03762` contains `@misc`, `year={2023}`, `eprint={1706.03762}`. Attention Is All You Need was first posted on arXiv in 2017, and a NeurIPS 2017 published version also exists. So the year in the official export must not be blindly read as the first-release year or the conference publication year.

This case does not prove that every arXiv export computes the year by the same rule. Per-version submission times and official publication records are used separately.

## 3. Data sources and access policy

### 3.1 Provider priority (Proposed)

| Provider | Priority | Role / constraints |
| --- | --- | --- |
| DBLP | P0 | Identifies CS conferences and journals, BibTeX, official venue data. Does not cover every paper. |
| Crossref / DOI resolver | P0 | DOIs across all fields and publisher-registered metadata; fills missing fields. |
| arXiv | P0 | Latest preprints, revisions, submission history, journal_ref and DOI links. |
| OpenReview | P1 (effectively core once ICLR is supported) | Official acceptance/publication status, identification of public submissions. Never classify a paper under review as a conference publication. |
| CVF Open Access | P1 | Verifies the official proceedings of CVPR, ICCV, WACV, etc. |
| PMLR | P1 | Proceedings of ICML, AISTATS, CoRL, etc.; pages, volume, series. |
| NeurIPS Proceedings | P1 | Official NeurIPS publication data. |
| ACL Anthology | P1 | Official publication data for ACL/EMNLP/NAACL/Findings, etc. |
| DataCite | P1 | Checks metadata of arXiv DOIs and DOIs from other registration agencies. Reachable through the DOI resolver. |
| OpenAlex | P2 | Finding search candidates, wider coverage across fields. Not treated as an authoritative source automatically. |
| Semantic Scholar | P2 | Helps find candidates. Commercial use and API limits to be reviewed separately. |
| PubMed, INSPIRE, zbMATH Open, etc. | Later | Expansion to other fields. |

Google Scholar has no official public search API, so it is not a core Provider. Unauthorized scraping and paid third-party APIs are not forced on the core features.

According to its official FAQ, DBLP adds `cs.*` arXiv papers monthly and does not sync arXiv revisions after the first DBLP entry. arXiv versions and published versions are also kept as separate records. So DBLP alone cannot adequately handle recent AI papers and their publication status.

### 3.2 API access

```http
GET https://dblp.org/search/publ/api?q=<urlencoded-title>&format=json&h=20
GET https://dblp.org/rec/<dblp-key>.bib
GET https://api.crossref.org/works/<doi>
GET https://api.crossref.org/works?query.bibliographic=<urlencoded-query>&rows=10
GET https://export.arxiv.org/api/query?id_list=<arxiv-id>
GET https://arxiv.org/bibtex/<arxiv-id>
```

DOI content negotiation:

```bash
curl -L -H 'Accept: application/vnd.citationstyles.csl+json' 'https://doi.org/<doi>'
curl -L -H 'Accept: application/x-bibtex' 'https://doi.org/<doi>'
```

Use structured source data where possible, and read BibTeX through a proper parser. DOI content negotiation supports several DOI registration agencies, but information can be lost in the schema conversion. Check the HTTP status, content type and actual parse result so that an HTML landing page is not mistaken for BibTeX.

DBLP, Crossref and arXiv need no paid account for ordinary public lookups, so the MVP can be designed on free APIs. However, free is not the same as unlimited or as permission for commercial reuse. For each Provider, check and record the current API limits, User-Agent/contact requests, license, caching terms and access policy. That official proceedings are reachable on the web does not mean automated collection is permitted. Rate-limit numbers given in an earlier conversation may change, so they are left out of the fixed spec.

## 4. Citation Engine architecture

```mermaid
flowchart TD
  PDF[Local PDF / existing metadata] --> EX[Identifier and metadata extraction]
  EX --> P[Provider coordinator / local cache]
  P --> D[DBLP]
  P --> C[Crossref / DOI]
  P --> A[arXiv]
  P --> O[Official Proceedings / OpenReview]
  D --> R[Identity and version resolution]
  C --> R
  A --> R
  O --> R
  R -->|Ambiguous| F[Optional semantic ranking / manual review]
  F --> V[Deterministic validation]
  R -->|Confirmed| V
  V --> M[Field-level merge and provenance]
  M --> N[Canonical metadata]
  N --> B[BibTeX serializer and validation]
  B --> U[Compact / Standard / Extended]
  U --> X[Copy to clipboard / optional .bib export]
```

### 4.1 Module boundaries (Proposed: language-independent design)

```text
PdfMetadataExtractor
MetadataProvider             # search(query), fetch(identifier), capability metadata
ProviderCoordinator          # parallel lookup, targeted second pass, rate limits, cache
IdentityResolver             # same work / different work / uncertain
VersionResolver              # preprint, submitted, accepted, published, withdrawn, etc.
SemanticResolver (optional)  # rank existing candidates only
FieldResolver                # validate and merge same manifestation only
VenueRegistry                # venue identity, track, year, canonical display name
CitationKeyAllocator         # stable keys and collision handling
BibTeXSerializer             # deterministic formatting by profile
BibTeXValidator              # parse / mandatory fields / escaping / key checks
CitationStore                # records, provenance, selected version, cached results
```

First get to know the existing Snowlit repository structure, tech stack, PDF handling, local storage and UI patterns. The names above are design examples; do not force a new language, server or runtime.

### 4.2 Canonical data model

Distinguish `work` (the conceptual identity of a research result) from `manifestation` (an individual preprint/conference/journal publication record).

```ts
// Conceptual TypeScript pseudo-code; fit the real schema to the app's existing stack.
type Evidence<T> = {
  value: T;
  provider: string;
  sourceUrl: string;
  sourceRecordId: string;
  retrievedAt: string;
  manifestationId: string;
};
type Person = {
  given?: string;
  family?: string;
  suffix?: string;
  literal?: string; // corporate author, or a name that cannot be split safely
  orcid?: string;
};
type PublicationStatus =
  'preprint' | 'submitted' | 'accepted' | 'published' |
  'withdrawn' | 'retracted' | 'unknown';
```

A paper record keeps the title, authors in order, publication type/status, year and dates (online/issue/first release/revision kept apart), venue id/name/track, pages, article number, volume, issue, series, publisher, editor, DOI, URL, arXiv ID/version/category, OpenReview/DBLP ID, relations, evidence, and conflict and missing states. Internal field names are kept separate from BibTeX field names.

Store provenance (source) for each field. Keep the original response or the evidence needed, and keep normalized values apart from user edits. CSL-JSON is useful as an interoperability reference, but the Snowlit-specific fields needed for sources and version relations are managed separately.

## 5. Paper identification and published-version decision

### 5.1 Basic order

1. Extract title, authors, DOI and arXiv ID from the PDF's first page and embedded metadata. The file name is a secondary clue. Check position and context so that a DOI appearing in the document's References is not picked as the target paper's DOI.
2. Look up explicit identifiers and search by title/author. Query the needed Providers in parallel or in stages to find the published version of the same paper.
3. Group candidates by work while keeping individual published versions apart. Compare normalized title, authors, year, IDs and official cross-links.
4. Confirm automatically only when unambiguous. When unclear, show the candidates to choose from.
5. Fill fields only from data verified to be the same manifestation. Never merge whole BibTeX entries blindly.
6. If the user explicitly picks a specific version, keep it. By default the verified published version comes first.

| Evidence | Default behaviour |
| --- | --- |
| Exact DOI/arXiv ID match + no serious contradiction in title/authors | That record may be selected automatically |
| Officially linked preprint ↔ publication | Same-work relation may be accepted |
| Normalized title and full author list match + enough version evidence | Candidate for automatic selection |
| Title changed, authors added, many similar titles | Look up more evidence; Jev/manual check if needed |
| Only the same title | No automatic confirmation |
| Different DOIs | Do not merge straight into the same published version; check whether a separate version relation exists |
| Clear conflict, e.g. an identifier pointing to a different paper | No automatic confirmation |
| API failure/timeout | Classify as lookup failure or partial result; never conclude unpublished |

Calibrate the title/author similarity algorithm and thresholds on a real dataset. Do not make an arbitrary cutoff such as `0.9` the final spec. An empty search result is not proof that a paper is unpublished.

### 5.2 Published-version selection policy

| Situation | Policy |
| --- | --- |
| Only arXiv found | Output the verified arXiv preprint; show that the published version is unconfirmed |
| arXiv and a published conference paper of the same work | Conference version selected by default |
| Published journal paper and the same preprint | Journal version selected by default |
| Conference paper and extended journal version | Keep as different publications; do not blindly replace with the newer journal version |
| Workshop/Findings/Main | Keep each track and publication identity; no automatic merging |
| Public OpenReview submission | Classify as preprint/submitted unless acceptance/publication is confirmed |
| Official ICLR published version | `@inproceedings` after verifying the official venue/status |
| Accepted but proceedings not yet published | Show the accepted status separately; never invent nonexistent volume/pages/DOI |
| Withdrawn/cancelled/retraction | Warn and exclude from automatic recommendation; the user can select it explicitly if needed |
| Citing a specific arXiv revision | Use that version's title, authors, year and ID |

If specific content in the paper exists only in the preprint, or the published version differs substantially, the user must be able to pick the version that matches the PDF directly.

### 5.3 Per-field conflicts and missing fields

- Use the exact publication record of the publisher/official proceedings and the DOI registration data as primary evidence, and make active use of DBLP for CS identification and venue cleanup. Do not assume that every field of a single Provider is always better.
- For arXiv fields, the arXiv record itself comes first. Do not mix the conference year with the arXiv year, or author lists and pages from different versions.
- Unresolved conflicts in core fields are left for the user to confirm. Missing non-core fields are allowed. Never output empty fields or guessed values.
- ICLR/OpenReview papers that have no pages by nature, and journals based on article numbers, are not treated as missing data. Do not turn the PDF's own page count into a published page range.
- Distinguish `missing`, `not_applicable`, `conflict`, `unavailable`. Completeness is judged against the fields that actually apply.

## 6. Jev (optional candidate rating)

TypeSafe's Jev is a decision model that returns a typed answer over predefined options. Per the official docs, a Choice returns the selected result, probabilities and confidence. Unlike an LLM that generates free text it can restrict the output to the candidates, but it does not prevent wrong judgments.

### Connection principles

- Off by default, optional BYOK. Lookup/copy/manual selection work normally without an API key or when it fails.
- Used, optionally, only for cases that local deterministic checks do not settle.
- Never send the whole PDF; after telling the user, send only the needed title, authors, year, part of the abstract / public metadata. Unpublished or anonymous-review material is not sent by default. The API key uses the app's existing security setup, such as OS secure storage.
- Restrict the interface so that Jev cannot write BibTeX, change bibliographic fields, or invent new IDs/venue names.
- Returned candidates go through deterministic checks again. Without additional evidence, do not confirm automatically; ask the user. A `None` option and high confidence do not guarantee a correct answer either.

```text
State: Target metadata + already retrieved candidate records
Question: Which candidate, if any, is the published version of the target work?
Options: candidate_1, candidate_2, ..., none, insufficient_evidence
Output: existing candidate IDs, choice/probabilities/confidence
Postcondition: hard conflicts cannot be overridden; require supporting evidence
```

Use a swappable `SemanticResolver` interface, and decide whether to adopt it after comparing against a deterministic-only baseline. Model version, cost, API schema, confidence calibration and sensitivity to candidate order are to be checked by experiment. The initial research found no directly similar Jev-based BibTeX tool, but that is no basis for claiming a first implementation. Prices change, so they are not fixed in the spec.

## 7. Snowlit BibTeX spec candidate (Snowlit Citation Standard v0.1)

### 7.1 Compatibility and the three presets

Classic BibTeX is the default. It must work with the `.bst` files provided by the major AI/CS venues and in Overleaf. Do not rely on BibLaTeX-only entry types, external macros, or the existence of separate `@proceedings` records.

| Field | Compact | Standard (default) | Extended |
| --- | :---: | :---: | :---: |
| title, author, year | Included | Included | Included |
| booktitle / journal | Included | Included | Included |
| pages (if present) | Included | Included | Included |
| volume / number (if applicable) | Included | Included | Included |
| DOI | Conditional* | Included | Included |
| URL | Conditional* | Conditional* | Included |
| publisher / series / editor | If required or needed for identification | When meaningful | Included |
| month / address / ISBN / ISSN | If required or needed for identification | Usually excluded | Included |
| arXiv identifier | Included | Included | Included |
| note | When needed for meaning | When needed for meaning | When needed for meaning |
| abstract / keywords / timestamp / bibsource | Excluded | Excluded | Excluded |

Every `Included` applies only when the field exists and is verified. *A DOI or URL is kept even in Compact when it is needed to identify the paper exactly. In Standard the official landing URL is kept when there is no DOI, and even with a DOI the URL is also output when the venue requires it or it is needed for identification. This policy refines an earlier proposal (drop the DOI from Compact entirely) to fit the goal of preserving exact identifiers. Exact identifiers matter for ACL/ARR and others. **Compact must never drop required fields or output wrong information.**

In Classic BibTeX, support for `eid`/article-number varies by `.bst`, so it must be kept in the internal model; the output policy for a verified article number (`pages`- or `note`-compatible) is settled after real style tests. ISSN/ISBN are included only when they fit the entry.

### 7.2 Entry type

| Publication type | Classic BibTeX type |
| --- | --- |
| Conference / official Workshop Proceedings | `@inproceedings` |
| Journal | `@article` |
| arXiv / general preprint | `@misc` |
| Technical report | `@techreport` |
| Thesis | `@phdthesis` / `@mastersthesis` |
| Book / chapter | `@book` / `@incollection` |
| Website / software, etc. | `@misc` (later scope) |

Theses (Snowlit rule, 2026-12-01): a Crossref `dissertation` becomes `@phdthesis` or `@mastersthesis` from its
stated degree, with `school` from its institution and `year` from its approval date when the issue date is empty
(Crossref often leaves it empty for theses). The DOI registrant (often a library agency) is not written as the
publisher. When the record states no degree, Snowlit does not guess PhD or master's: the entry is `@misc` with
`howpublished = {Thesis, <school>}`.

Required fields per type also apply. For example, `@inproceedings` needs author/title/booktitle/year, `@article` author/title/journal/year, `@techreport` institution, a thesis school, and so on. Even though classic BibTeX has no required fields for `@misc`, Snowlit requires title/author/year/verifiable identifying evidence for paper citations. If any is missing, show a warning or an unconfirmed state.

### 7.3 arXiv handling in detail

In AI, `@article` + `journal = {arXiv preprint arXiv:...}` is widely used, but arXiv itself is not a journal. arXiv's official export gives `@misc` + `eprint`, `archivePrefix`, `primaryClass`, URL. Snowlit's own default policy is proposed as **`@misc` + `howpublished`**, to make it more likely that existing `.bst` files show the identifier. `eprint` and the like are kept internally but left out of the default output for fear of duplicate display. The final decision comes after testing the major templates.

Standard example (a fictional preprint; only illustrates the output format for real data):

```bibtex
@misc{example2026paper,
  title        = {Example Paper},
  author       = {Example, Alice and Example, Bob},
  year         = {2026},
  howpublished = {arXiv preprint arXiv:YYMM.NNNNN},
  url          = {https://arxiv.org/abs/YYMM.NNNNN}
}
```

The example above is a fictional paper with a placeholder ID; do not use it in real citations. Compact keeps the arXiv ID in `howpublished` and may drop the URL. Standard adds a verified DOI if there is one. Extended adds the official URL, the verified dates of that version, etc. Even though the `10.48550/arXiv.<id>` form is known, do not generate it without confirming the actual DataCite registration and that it matches the paper.

Version policy (Proposed):

- A general preprint citation uses the first-release year and the unversioned ID by default. Both the first-release and the latest-revision dates are kept internally.
- When the title/authors of the first and latest versions differ materially, do not blindly mix the first year with the latest metadata. Make the date, title, authors and `vN` ID consistent with the specific version chosen.
- When referring to a specific version, use the `vN` ID, that version's year and the official version URL. Use a version-specific DOI only when its registration is confirmed.
- When a published version of the same work is confirmed, use its publication year and metadata. A citation key already issued is not changed automatically.

### 7.4 Citation key

Candidate default rule: `firstAuthorSurname + year + firstSignificantTitleWord`.

Examples: `vaswani2017attention`, `he2016deep`, `kirillov2023segment`, `devlin2019bert`.

- Lowercase English letters, ASCII-safe characters. When transliterating Unicode names for the key only, use a deterministic library. The original text of the actual author field is kept.
- The first significant word of the title, skipping English stopwords (A, An, The, etc.). Keep a fixed stopword list and a rule version.
- On a collision (same-name authors, same key), add the suffix `a`, `b`, `c`. Allocated per library and kept persistent. Exceptions such as an empty author/year are handled explicitly.
- Presets, re-lookup and changing to the published version never change an issued key. It changes only when the user wants it to.
- Unless an external Overleaf `.bib` is read, collisions with external keys cannot be ruled out. Importing an existing `.bib` / collision checking may be supported later.

### 7.5 Authors, title, venue

Authors: `Last, First` by default, but only with trusted structured name data. Keep the full author list and order; never abbreviate to `et al.`. If the original has only initials, do not guess the expansion. Test compound surnames, particles, suffixes, Korean and Chinese names, corporate authors (extra braces) and name order. Names that cannot be split safely are kept in their original form.

Title: keep the original; braces may be added to protect the case of acronyms/proper nouns such as BERT, GPT-4, SAM 2, ImageNet. Keep protective braces from the source, and add protection only where a regex/dictionary makes it safe. Never wrap the whole title in double braces unconditionally or fix Title Case with an LLM. Existing TeX macros, math and special characters are also kept.

Venue Registry: manage official names by `venueId + year + track`. Use the same venue name in every preset; Compact does not output the venue as an abbreviation only. Abbreviating venue names may be considered later as a separate policy.

| venueId | Representative name (actual name per year needs verification) |
| --- | --- |
| cvpr | Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition |
| iccv | Proceedings of the IEEE/CVF International Conference on Computer Vision |
| eccv | European Conference on Computer Vision (LNCS volume and part kept separately) |
| neurips | Advances in Neural Information Processing Systems |
| icml | Proceedings of the International Conference on Machine Learning (check the actual ordinal/volume) |
| iclr | International Conference on Learning Representations |
| aaai | Proceedings of the AAAI Conference on Artificial Intelligence |
| acl | Proceedings of the Annual Meeting of the Association for Computational Linguistics |
| wacv | Proceedings of the IEEE/CVF Winter Conference on Applications of Computer Vision |
| acmmm | Proceedings of the ACM International Conference on Multimedia |

The table above is a starting point for cleaning up aliases, not an exact string dictionary for every year. Check older IEEE/CVF forms, NIPS, ACL Findings, workshops, demo/short tracks, and the actual proceedings names and ordinals. Never output an arbitrarily synthesized official name; for an unknown venue keep the source's official name.

### 7.6 Serializer rules

| Item | Default (Proposed) |
| --- | --- |
| Entry/field case | Lowercase (standard-compatible field aliases handled separately where needed) |
| Indentation | 2 spaces |
| Alignment | Equals signs aligned within an entry |
| String values | Braces |
| Field ordering | Fixed order per type; the same order shared by all three presets |
| Field order example | title, author, booktitle/journal/howpublished, year, pages, volume, number, doi, url, series, publisher, editor, month, address, isbn, issn, note |
| Line wrapping | One field per line by default; arbitrary line breaks must never change a value |
| Pages | `770--778` (normalize verified ranges only) |
| DOI | `10.xxx/...` bare identifier (URL prefix removed; the meaning of the original ID kept) |
| URL | Official landing URL first; no tracking parameters or arbitrary links |
| Empty fields | Omitted |
| Last field comma | Omitted |
| Entries | Separated by 1 blank line; UTF-8 file/clipboard |
| External dependencies | Resolved inline so that no `@string` or external crossref entry is needed |
| LaTeX escaping | Use a real parser/serializer; do not double-escape existing macros and braces |

Unicode is not always safe in Classic BibTeX + pdfLaTeX. Verify the available Unicode→LaTeX conversion, and warn about characters or names that cannot be represented, without losing data. Settle the default encoding policy by testing real engine and template combinations. Test how `%`, `&`, `_`, `#`, `$`, `{}`, `\\`, accents, math and URL/DOI fields are each handled.

### 7.7 The three presets for one published version

A proposed format using ResNet's CVPR 2016 publication data. The output below is not copied verbatim from an actual API result; compare it with the official record again before adopting it as a formal fixture. The rule that Compact keeps the DOI selectively applies together with the example below (which assumes the pages and the official venue are enough to identify the paper).

**Compact**

```bibtex
@inproceedings{he2016deep,
  title     = {Deep Residual Learning for Image Recognition},
  author    = {He, Kaiming and Zhang, Xiangyu and Ren, Shaoqing and Sun, Jian},
  booktitle = {2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR)},
  year      = {2016},
  pages     = {770--778}
}
```

**Standard**

```bibtex
@inproceedings{he2016deep,
  title     = {Deep Residual Learning for Image Recognition},
  author    = {He, Kaiming and Zhang, Xiangyu and Ren, Shaoqing and Sun, Jian},
  booktitle = {2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR)},
  year      = {2016},
  pages     = {770--778},
  doi       = {10.1109/CVPR.2016.90}
}
```

**Extended**

```bibtex
@inproceedings{he2016deep,
  title     = {Deep Residual Learning for Image Recognition},
  author    = {He, Kaiming and Zhang, Xiangyu and Ren, Shaoqing and Sun, Jian},
  booktitle = {2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR)},
  year      = {2016},
  pages     = {770--778},
  doi       = {10.1109/CVPR.2016.90},
  url       = {https://doi.org/10.1109/CVPR.2016.90},
  publisher = {IEEE Computer Society}
}
```

Presets only change which fields are included. If Extended has no extra metadata, output identical to Standard is normal. Whether Extended's URL may repeat the same identifier as the DOI URL is decided after style tests.

## 8. Existing implementations and reference projects

Competing on originality is not the goal. That similar projects already exist is qualitative evidence that the pain is felt by several users. It does not prove market size, monetization potential, or better accuracy than existing tools.

| Project | What to learn from it | Link |
| --- | --- | --- |
| TheRightBibTeX | The closest Citation Engine. Parallel multi-source lookup, same-work grouping and version distinction, per-field sources, published version first, key preservation, folders and a local web UI, recorded fixtures. 15+ Providers according to its public description. | [GitHub](https://github.com/marcpinet/therightbibtex), [PyPI](https://pypi.org/project/therightbibtex/) |
| BibCleaner | Reference for cleaning existing `.bib` files and filling missing data, and for venue and name normalization. | [GitHub](https://github.com/hzahera/BibCleaner) |
| Rebiber | Updates existing arXiv citations from official DBLP/ACL publication records. | [GitHub](https://github.com/yuchenlin/rebiber) |
| Better BibTeX for Zotero | Reference for key generation/pinning, LaTeX conversion and the BibTeX export implementation. | [Docs](https://retorque.re/zotero-better-bibtex/), [GitHub](https://github.com/retorquere/zotero-better-bibtex) |
| BibTeX Tidy | Reference for formatting existing BibTeX strings and for its parser/formatter. | [GitHub](https://github.com/FlamingTempura/bibtex-tidy) |
| Citation.js | Reference for CSL-JSON/BibTeX conversion and structured metadata handling. | [GitHub](https://github.com/citation-js/citation-js) |
| Lume | A local academic paper organizer with a similar product shape; reference for PDF, AI and metadata UX. The public repo is marked Prototype Stage. | [GitHub](https://github.com/LumeResearch/Lume) |
| Papyrus | UX reference for a macOS/iOS app for reading and organizing research papers. | [Website](https://zendax673.github.io/papyrus-release/index.html) |
| Zotero / Paperpile / JabRef | Existing user workflows and the baseline for comparative evaluation. | [Zotero](https://www.zotero.org/), [Paperpile](https://paperpile.com/), [JabRef](https://www.jabref.org/) |

Further candidates to look at: [SimBiber](https://github.com/MLNLP-World/SimBiber), [BibTeX Updater](https://github.com/rpatrik96/bibtexupdater), [BibTeX Cleaning Agent](https://github.com/tohoku-nlp/bibtex-cleaning-agent). The implementation details of these three projects were not rechecked for this handoff; review them before use.

**The development agent's first target is TheRightBibTeX.** According to its README it already implements many of the design items in this document. In particular, check `engine.py`, `sources/`, `bibtex.py`, `venues.py`, `query.py`, `pdfinfo.py`, `tests/`. Look at its internals and test quality directly, and decide whether reuse, porting or reference suits Snowlit. Also look at BibCleaner/Rebiber's venue mapping and published-version updating, and Better BibTeX's key/escaping logic.

The actual code of existing libraries, license compatibility, bundled data and the redistribution terms of dependencies have not been audited yet. Check them before copying code or forking. A project being public does not mean every part of its code and data can be redistributed. Whether to make the whole product depend on an existing project or to bring in a new Python runtime is decided by comparison with the existing Snowlit structure.

## 9. UX and failure handling

The default screen uses a metadata panel or a `Copy BibTeX` action in the toolbar that does not get in the way of the existing PDF reading UI. Standard is the default when copying, and a simple dropdown/segmented control remembers a Compact/Extended choice. Do not make the user set data sources or format details every time.

| State | UI policy |
| --- | --- |
| Verified record | Copy right away. Show venue/year and source link. |
| Looking up | Show progress. For already cached results, show whether they are stale. |
| Only preprint found | `Preprint · published version not found` or an equivalent label. Never show it as confirmed unpublished. |
| Conflicting candidates | The user chooses after comparing title/authors/venue/year/ID. Jev is an optional recommendation. |
| Some fields missing | Warn only when a field that actually applies is missing. Acceptable partial results can be copied. |
| API connection failure | Retry, use the cache, or manual input. A state separate from not found. |
| New published version found | Explain the changes and that the citation key is kept. Never overwrite an earlier user choice. |
| Withdrawn/retraction | Clear warning. Excluded from automatic recommendation. |

A Verified/Source-backed label must accurately reflect the actual evidence and matching state. Do not present it as meaning no field can be wrong. Source details can be expanded only when needed. PDFs stay local by default; only the needed bibliographic search terms are sent to external Providers.

## 10. Verification and evaluation plan

### 10.1 Test layers

1. **Unit:** DOI/arXiv ID parsing, title normalization, author names, key stability/collisions, field-level merge, venue registry, parser/serializer, escaping.
2. **Recorded integration:** store real Provider responses as fixtures and replay them offline. Include invalid IDs, duplicates, timeouts, API schema changes and partial lookup failures. Live API smoke tests run separately.
3. **Golden output:** pin the expected result for the three presets of each entry type and check for regressions. With the data and rule versions pinned, the results must be identical.
4. **Compilation:** compile each preset's `.bib` independently in the same environment as the official LaTeX templates, and check the `.blg`, `.bbl` and final PDF. Batch checks with `\\nocite{*}` are possible. A plain compile success does not guarantee bibliographic accuracy.
5. **UX:** measure the user input and the number of manual fixes needed from opening a PDF to pasting the default BibTeX into Overleaf.

### 10.2 Required test environments

| Environment | What is verified |
| --- | --- |
| CVPR/ICCV | Official IEEE/CVF template and `.bst` |
| NeurIPS | That year's official template and the allowed natbib styles |
| ICML | That year's official PMLR/ICML template |
| ICLR | That year's official template |
| ACL/EMNLP | Official ACL template and `acl_natbib.bst` |
| ACM, IEEE Transactions | CS journal and proceedings compatibility |
| Generic | `plain`, `unsrt`, `plainnat` and the needed TeX engines |

Pin the exact template file names per downloaded release. Record the compile engine, TeX Live version and template commit/version. Check that DOI/URL/arXiv ID are actually printed in the `.bbl`, and that the same information is not printed twice. The final citation style a venue requires is the template's job.

### 10.3 Regression corpus

Proposed: start with a smoke test of 50–100 papers, mostly representative AI/CS venue papers and arXiv, then grow to 20–50 per venue and several hundred overall. Adjust sample sizes to development resources. The user's own paper library is a realistic evaluation dataset.

Required cases: only a published version exists, latest arXiv only, arXiv→conference, title changed, authors added, year changed, workshop/main/Findings, conference→extended journal version, public OpenReview submission vs official acceptance, papers without pages, article numbers, Unicode/TeX in names, corporate authors and very large author lists, titles with math and proper nouns, wrong DOI, similar titles, retracted papers, all APIs failing, key collisions with an external `.bib`.

Ground truth is built by directly verifying official publication records and arXiv version data. Using DBLP results as ground truth as is would bias toward DBLP-based methods, so avoid it. Baselines to consider: Zotero default export, Zotero+Better BibTeX, DBLP alone, DOI/Crossref alone, TheRightBibTeX, Snowlit deterministic-only, Snowlit+optional Jev.

| Metric | Definition / target |
| --- | --- |
| Auto-match precision | Share of automatic confirmations that are the correct manifestation. Top optimization priority. |
| Auto-match coverage | Share of all evaluation cases that can be confirmed automatically. Reported together with precision. |
| Metadata accuracy | Share of output semantic fields that match the official evidence. |
| Metadata completeness | Share of applicable, actually verifiable fields that are included. Evaluated per preset. |
| Published-version resolution | Share of cases where a published version actually exists and is correctly found and proposed. |
| Wrong identifier rate | Share of DOI/URL/arXiv IDs that point to a different paper. Target 0. |
| Unsupported/generated fields | Number of values without a valid source or a stated deterministic normalization rule. Target 0. |
| Compilation success | Success rate per target template; warnings and identifier/case damage counted separately. |
| Format consistency | Adherence to the same schema and preset rules, and reproducibility of the output. |
| Manual correction rate | Share of cases where the user must edit after copying BibTeX. |
| Latency | p50/p95 for cold lookup and cache hit. |

Jev evaluation covers precision/coverage on the subset of ambiguous candidates, calibration, cost/latency, sensitivity to candidate order, and none/insufficient-evidence cases. If the results do not improve, do not implement the optional resolver, or keep it off by default.

## 11. Implementation order (Proposed, for the development agent)

- [ ] First survey the existing Snowlit repo's PDF extraction, storage, UI and language/dependencies, and list the integration points that fit the design.
- [ ] Check the code/license/data of TheRightBibTeX and other related projects, and choose a reuse strategy.
- [ ] Pick a BibTeX parser/serializer that fits the existing tech stack; define the canonical metadata and provenance model.
- [ ] Implement the P0 Providers (DBLP, Crossref/DOI, arXiv) and build offline fixtures. Decide whether OpenReview is part of initial ICLR support.
- [ ] Implement a minimal Identity/Version Resolver, field merge, key allocator and venue registry.
- [ ] Write the Standard / Compact / Extended serializer and golden outputs.
- [ ] Integrate one-click copy, source/status, a simple preset switch and ambiguity handling into the existing PDF Reader UI.
- [ ] Add compile tests for the major official proceedings and per venue; compare with baselines and refine the policy.
- [ ] Evaluate/integrate the optional Jev adapter only after a deterministic baseline is in place.
- [ ] Publish the final rules as a versioned document and settle marketing copy based on real test results.

Rather than sticking rigidly to the order above, the development agent should first check the existing code and libraries and plan with minimal changes. **A stable feature that is actually used often comes first, not proof of originality.**

## 12. Decided direction and open decisions

**Decided:** PDF Reader at the centre; folder sorting; local-first; AI/CS first; accurate, consistent BibTeX based on multiple sources; a simple UX that pastes straight into Overleaf; no bibliographic data made by generative AI; optional Jev; three-preset structure. Originality itself is not a goal.

**Proposed, so not decided yet:** Standard as the default, Classic BibTeX first, Compact's conditional identifiers, `@misc` + `howpublished`, the first-arXiv-year policy, the key algorithm, the venue registry representation, article-number mapping, Unicode/LaTeX conversion, the P0/P1 split, UI placement, performance targets and the implementation schedule. These may change based on venue requirements and real compile results.

**Research limits:** public documents and repo descriptions were reviewed, but the internal code of the Snowlit repo itself was not read. Competing tools were not installed or run, and the APIs' full coverage/accuracy and rate limits were not measured. No real BibTeX compile suite or Jev matching benchmark was run either. So avoid claims such as perfect accuracy, compatibility with every venue, Zero Error or first implementation. Being able to remove the generative-AI path for bibliographic data is not the same as having zero data/matching errors.

## 13. Official sources and links

The links below are sources to recheck during development. [Rechecked] marks pages checked directly while writing this handoff; [Reference] marks pages from earlier research or implementation references whose detailed policies need rechecking for their latest state.

### Official policies and BibTeX

- [Rechecked] CVPR 2026 Author Guidelines — https://cvpr.thecvf.com/Conferences/2026/AuthorGuidelines
- [Rechecked] ICML 2026 Author Instructions — https://icml.cc/Conferences/2026/AuthorInstructions
- [Rechecked] ACL Rolling Review guidelines on problematic references — https://github.com/acl-org/aclrollingreview/blob/main/references.md
- [Rechecked] ACL Rolling Review citation policy — https://www.aclweb.org/portal/content/acl-rolling-review
- [Reference] NeurIPS — https://neurips.cc/
- [Reference] ICLR — https://iclr.cc/
- [Reference] Classic BibTeX documentation — https://ctan.org/pkg/bibtex
- [Reference] Overleaf: Bibliography management with BibTeX — https://www.overleaf.com/learn/latex/Bibliography_management_with_bibtex

### Data sources and APIs

- [Rechecked] DBLP Search API — https://dblp.org/faq/13501473.html
- [Rechecked] DBLP arXiv handling FAQ — https://dblp.org/faq/How%2Bdoes%2Bdblp%2Bhandle%2BarXiv%2Bpublications.html
- [Reference] DBLP XML data — https://dblp.org/xml/
- [Rechecked] Crossref Content Negotiation — https://www.crossref.org/documentation/retrieve-metadata/content-negotiation
- [Reference] Crossref REST API — https://www.crossref.org/documentation/retrieve-metadata/rest-api/
- [Reference] arXiv API manual — https://info.arxiv.org/help/api/user-manual.html
- [Rechecked] arXiv official BibTeX example (Attention Is All You Need) — https://arxiv.org/bibtex/1706.03762
- [Reference] arXiv record/version history — https://arxiv.org/abs/1706.03762
- [Reference] DataCite API — https://support.datacite.org/docs/api
- [Reference] OpenReview API — https://docs.openreview.net/
- [Reference] CVF Open Access — https://openaccess.thecvf.com/
- [Reference] PMLR — https://proceedings.mlr.press/
- [Reference] NeurIPS Proceedings — https://proceedings.neurips.cc/
- [Reference] ACL Anthology — https://aclanthology.org/
- [Reference] BERT official citation metadata — https://aclanthology.org/N19-1423/
- [Reference] OpenAlex documentation — https://docs.openalex.org/
- [Reference] Semantic Scholar API — https://www.semanticscholar.org/product/api

### Existing projects and Jev

- [Rechecked] TheRightBibTeX public documentation — https://pypi.org/project/therightbibtex/
- [Reference] TheRightBibTeX source — https://github.com/marcpinet/therightbibtex
- [Rechecked] BibCleaner — https://github.com/hzahera/BibCleaner
- [Rechecked] Rebiber — https://github.com/yuchenlin/rebiber
- [Rechecked] Lume — https://github.com/LumeResearch/Lume
- [Reference] Better BibTeX — https://retorque.re/zotero-better-bibtex/
- [Reference] BibTeX Tidy — https://github.com/FlamingTempura/bibtex-tidy
- [Reference] Citation.js — https://citation.js.org/
- [Rechecked] TypeSafe Jev official quick start — https://docs.typesafe.ai/introduction/quickstart
- [Rechecked] TypeSafe ecosystem/tools — https://www.typesafeai.org/tools
- [Reference] Awesome Jev community projects — https://github.com/hellogumbo/awesome-jev

---

**Development direction in one sentence:** Snowlit is a PDF Reader that spares researchers who read papers from opening other sites or programs to fix citation data, and the Citation Engine is the tool that compares and verifies trusted external bibliographic data and outputs it as consistent Classic BibTeX.

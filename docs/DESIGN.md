---
version: alpha
name: Snowlit
description: A calm, dense reading tool for researchers. Snow, mountain slate, night and lamplight, taken from the banner.
colors:
  primary: "#1B3C53"        # Night: the one solid action per view
  accent: "#456882"         # Mountain: links, selection, focus
  ai: "#E9A54B"             # Lamplight: only what the AI did or will do
  on-ai: "#1B2A36"
  light:
    canvas: "#F5F7FA"       # Snow
    surface: "#FFFFFF"
    sunk: "#EBEFF4"
    hairline: "#D9E1E8"
    ink: "#1D2B38"
    ink-secondary: "#566676"
    ink-faint: "#606E7B"
    accent-soft: "#E2EAF1"
    on-primary: "#F5F7FA"
    ai-wash: "#F8EAD3"
    ai-line: "#B8792A"
    ok: "#3C7558"
    ok-soft: "#E3EFE8"
    preprint: "#7A6440"
    preprint-soft: "#F3EEE4"
    warn: "#A4532E"
    warn-soft: "#F8ECE5"
  dark:
    canvas: "#121C26"
    surface: "#182532"
    sunk: "#0D151D"
    hairline: "#26384A"
    ink: "#E6ECF2"
    ink-secondary: "#A5B4C2"
    ink-faint: "#8C99A7"
    accent: "#9DB7CC"
    accent-soft: "#1F3244"
    primary: "#DCE6EE"
    on-primary: "#121C26"
    ai-wash: "#3D2F1C"
    ai-line: "#E9A54B"
    ok: "#8FD0AD"
    ok-soft: "#22362C"
    preprint: "#D2B98A"
    preprint-soft: "#3A3326"
    warn: "#E3A07A"
    warn-soft: "#3A2A20"
typography:
  caption:
    fontFamily: system-ui
    fontSize: 11px
    fontWeight: 500
    lineHeight: 1.4
  meta:
    fontFamily: system-ui
    fontSize: 12px
    fontWeight: 400
    lineHeight: 1.45
  ui-sm:
    fontFamily: system-ui
    fontSize: 13px
    fontWeight: 400
    lineHeight: 1.45
  ui:
    fontFamily: system-ui
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.45
  reading:
    fontFamily: system-ui
    fontSize: 15px
    fontWeight: 400
    lineHeight: 1.65
  item-title:
    fontFamily: system-ui
    fontSize: 15px
    fontWeight: 600
    lineHeight: 1.35
  heading:
    fontFamily: system-ui
    fontSize: 18px
    fontWeight: 600
    lineHeight: 1.3
  brand:
    fontFamily: Georgia
    fontSize: 20px
    fontWeight: 400
    lineHeight: 1
  code:
    fontFamily: ui-monospace
    fontSize: 12px
    fontWeight: 400
    lineHeight: 1.5
rounded:
  xs: 4px
  sm: 6px
  md: 8px
  lg: 12px
  full: 999px
spacing:
  1: 4px
  2: 8px
  3: 12px
  4: 16px
  6: 24px
  8: 32px
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 160ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 100ms
    delay: 0ms
    timingFunction: ease-in
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.light.on-primary}"
    typography: "{typography.ui-sm}"
    rounded: "{rounded.md}"
    padding: 6px 12px
    height: 30px
  button-ai:
    backgroundColor: "{colors.ai}"
    textColor: "{colors.on-ai}"
    typography: "{typography.ui-sm}"
    rounded: "{rounded.md}"
    padding: 6px 12px
  button-ghost:
    backgroundColor: "{colors.light.surface}"
    textColor: "{colors.light.ink}"
    rounded: "{rounded.md}"
    padding: 6px 12px
  button-icon:
    textColor: "{colors.light.ink-secondary}"
    rounded: "{rounded.sm}"
    size: 30px
  input:
    backgroundColor: "{colors.light.surface}"
    textColor: "{colors.light.ink}"
    typography: "{typography.ui}"
    rounded: "{rounded.sm}"
    padding: 6px 9px
  badge-ok:
    backgroundColor: "{colors.light.ok-soft}"
    textColor: "{colors.light.ok}"
    typography: "{typography.caption}"
    rounded: "{rounded.full}"
    padding: 1px 7px
  badge-preprint:
    backgroundColor: "{colors.light.preprint-soft}"
    textColor: "{colors.light.preprint}"
    typography: "{typography.caption}"
    rounded: "{rounded.full}"
    padding: 1px 7px
  badge-warn:
    backgroundColor: "{colors.light.warn-soft}"
    textColor: "{colors.light.warn}"
    typography: "{typography.caption}"
    rounded: "{rounded.full}"
    padding: 1px 7px
  key-chip:
    backgroundColor: "{colors.light.sunk}"
    textColor: "{colors.light.ink-secondary}"
    typography: "{typography.code}"
    rounded: "{rounded.xs}"
    padding: 1px 6px
  notice:
    backgroundColor: "{colors.light.accent-soft}"
    textColor: "{colors.light.ink}"
    typography: "{typography.ui-sm}"
    rounded: "{rounded.md}"
    padding: 8px 12px
  code-block:
    backgroundColor: "{colors.light.sunk}"
    textColor: "{colors.light.ink}"
    typography: "{typography.code}"
    rounded: "{rounded.md}"
    padding: 12px
  popover:
    backgroundColor: "{colors.light.surface}"
    textColor: "{colors.light.ink}"
    rounded: "{rounded.lg}"
    padding: 4px
  dialog:
    backgroundColor: "{colors.light.surface}"
    textColor: "{colors.light.ink}"
    rounded: "{rounded.lg}"
    padding: 20px 24px
---

# Snowlit design

How Snowlit looks, reads and behaves. The tokens above are normative and mirror the custom properties at the
top of `frontend/src/styles.css`; change both together. The principles in [AGENTS.md](../AGENTS.md) win over
anything here.

The rules marked **Rule** are hard rules: a change that breaks one is a bug, not a style choice. They were
chosen (2026-12-01) from a survey of about 30 published DESIGN.md files (Google's design.md format, the
community collection at getdesign.md) and kept only where they fit a dense reading tool; Snowlit's own look
stays its own (principle 9: never another product's colours, icons or wording).

## Overview

A researcher spends hours in Snowlit reading papers and checking citations. The interface should feel like a
quiet desk under a lamp: cool, even surfaces that recede, the paper as the brightest thing on screen, and a
single warm light where the AI has worked.

- **One UI, two windows.** The Snowlit server is the app. The desktop app and the browser (directly or through
  the extension) are two windows onto the same server, library and screens. Nothing in the UI may depend on
  running inside the desktop app; every screen has a URL (`/#/paper/<id>`).
- **Familiar layout, our own look.** The arrangement follows the paper readers people already know
  (principle 2); colours, icons and words are Snowlit's.
- **What makes it Snowlit:** verified bibliography up front (the paper's bibliography card with source badge
  and pinned key sits at the top of the AI panel and on every library row); the AI is always named (every AI
  section says which connection and model answers it, principle 5); lamplight marks the AI's work.

## Colors

Taken from the README banner: cool snow, the slate blue of the mountains, the night, and the lamplight.
Deliberately away from purple, a yellow moon on a night sky, and bright blue, which other paper readers use.

| Role | Light | Dark | Use |
|---|---|---|---|
| Canvas / surface / sunk | `#F5F7FA` / `#FFFFFF` / `#EBEFF4` | `#121C26` / `#182532` / `#0D151D` | app background, panels and cards, wells (code, inputs at rest) |
| Hairline | `#D9E1E8` | `#26384A` | every border and divider |
| Ink / secondary / faint | `#1D2B38` / `#566676` / `#606E7B` | `#E6ECF2` / `#A5B4C2` / `#8C99A7` | text, three steps |
| Primary (Night) | `#1B3C53` | `#DCE6EE` | the one solid action per view |
| Accent (Mountain) | `#456882` | `#9DB7CC` | links, selection, focus, the active item |
| Lamplight | `#E9A54B` | `#E9A54B` | AI actions and AI marks only |
| Status | ok, preprint, warn (soft fill + strong text) | same roles | bibliography status, notices |

- **Rule: one accent, one AI light, one primary.** Mountain is the only interactive accent; Lamplight is
  only for what the AI did or will do (AI buttons, AI highlights, AI results); Night fills at most one
  primary button per view or group. No other hues except the status set and the user's own highlight
  colours. No decorative gradients.
- **Rule: text never pure black or pure white.** Ink is a tinted near-black (`#1D2B38`) on light and an
  off-white (`#E6ECF2`) on dark, which also cuts glare in long sessions.
- **Rule: every text colour passes WCAG AA (4.5:1) on every surface it sits on**, in both themes, including
  faint text and badge text. Hierarchy comes from size and weight, never from fading text below AA.
  (Checked 2026-12-01: faint ink and the "verified" badge were raised to pass.)
- **Rule: status is never colour alone.** A badge always carries its word ("DBLP 확인", "프리프린트"); AI
  highlights differ from the user's by shape (a pale wash with an underline vs a plain fill), because amber
  and yellow look alike to many colour-blind readers.
- **Rule: dark mode is built from the surface ladder**, not from shadows: canvas → surface → sunk, each
  separated by a hairline. Lamplight stays the same in both themes and always carries dark text.
- PDF pages stay white in both themes. The theme follows the operating system; Settings can pin one.

## Typography

The operating system's own UI font (Apple SD Gothic Neo, Malgun Gothic, Noto Sans CJK and their Latin
counterparts): no bundled web fonts (principle 1), and Korean and English set together without a mismatch.

| Token | Size / line-height / weight | Use |
|---|---|---|
| caption | 11 / 1.4 / 500 | badges, keyboard hints. The smallest size anywhere |
| meta | 12 / 1.45 / 400 | hints, secondary lines, small labels |
| ui-sm | 13 / 1.45 / 400 | menus, notices, buttons |
| ui | 14 / 1.45 / 400 | default interface text, inputs |
| reading | 15 / 1.65 / 400 | AI answers, summaries, translations, notes: anything read as prose |
| item-title | 15 / 1.35 / 600 | paper titles in lists |
| heading | 18 / 1.3 / 600 | panel and section titles |
| brand | 20 Georgia / 400 | the wordmark only |
| code | 12 mono / 1.5 | BibTeX, citation keys, commands |

- **Rule: six text sizes** (11, 12, 13, 14, 15, 18) plus the wordmark. Nothing below 11 px.
- **Rule: prose is set for reading:** 15 px, line-height at least 1.6, at most about 72 characters per line.
  Reading text is never squeezed into interface sizes to fit more.
- **Rule: weights are 400 and 600 only.** No bold 700+, no heavy headings; hierarchy is size first, then
  weight, then colour.
- **Rule: sentence case, no all-caps tracked labels.** Korean has no case; English labels and buttons are in
  sentence case.

## Layout

**Reader**
- A narrow left rail: library, outline, settings, theme.
- A slim top bar: the paper's title on the left; page, zoom and the reading tools (AI highlights, region
  capture, translation view) in the middle; BibTeX copy on the right.
- The right side: a panel and an icon rail that switches it (clicking the active icon folds the panel):
  AI (bibliography card, 3-line summary, detailed summary, conversation with the message box docked at the
  bottom), highlights, translation, bibliography and folders.
- Selecting text opens a vertical menu with shortcut keys: explain `E`, translate `T`, highlight `H` (with
  colours), ask `Enter`, copy.

**Library**
- A list, not a table: title, authors, venue and year, then the bibliography status badge and the pinned
  citation key on every row. A table view with chosen columns can come later as a second view.

**Settings**
- A large dialog: a sidebar with a search box and the sections (General, Library, Reading and translation,
  BibTeX, AI connections, AI per feature, Decision API, Token usage, Browser extension, Server connection);
  one section shows at a time. Search filters rows across all sections. Below 720 px the sidebar becomes a
  section picker above the content.
- Every setting is a row: label and a one-line description on the left, the control on the right (wide controls
  such as lists and text areas go under the label). Advanced options fold away inside their own section.
- Each change saves at once; a text field saves when it is left or on Enter, and Esc puts back the saved value.
  The row says "Saved" for a moment, or why it was not saved (the previous value comes back). Only Close in the footer.

- **Rule: 4 px spacing grid** (4, 8, 12, 16, 24, 32). Panels pad 16; list rows pad 12 vertically.
- **Rule: content keeps a readable width.** Prose columns stop at about 72 characters; the library list
  stops at 1080 px instead of stretching across a wide window.
- **Rule: the PDF is the brightest, largest thing on the reader screen.** Chrome around it stays quiet and
  narrow; panels can be folded.

## Elevation & Depth

- **Rule: hairline before shadow.** Structure (panels, cards in a panel, list rows, inputs) is drawn with a
  1 px hairline and surface steps, never with shadows.
- **Rule: shadows only for surfaces that float above the page** — menus, popovers, the selection menu, the
  floating explain/translate card, link previews and dialogs — and they all use the one `--shadow` token.
  PDF pages have their own soft page shadow.

## Shapes

- **Rule: five radii.** xs 4 (chips, citation keys, inline marks), sm 6 (inputs, menu rows, icon buttons,
  list rows), md 8 (buttons, notices, code blocks, cards inside a panel), lg 12 (anything floating: popovers,
  menus, dialogs, the floating card), full (status badges, segmented controls); circles for avatars and dots.
  No other values. Text highlights in the PDF may use 2 px to follow the glyphs.

## Motion & Micro-interaction

- **Rule: motion only answers an action.** Hover and press change colour (120 ms, ease-out); a surface that
  opens fades and moves at most 4 px (160 ms); it closes faster (100 ms). Nothing lifts, scales or bounces on
  hover, and nothing moves on its own except the loading spinner and the streaming cursor.
- **Rule: animate only opacity and transform**, and honour `prefers-reduced-motion`: then transitions and
  animations are cut to nearly nothing (the spinner keeps turning, slowly).
- **PDF zoom** (pinch, Ctrl/Cmd + wheel, Ctrl/Cmd + `+`/`-`/`0`) zooms the pages, never the surrounding UI.
  During the gesture the pages scale with a CSS transform; when it pauses they re-render sharp at the new
  size, keeping the point under the cursor in place.

## Voice & Content Strategy

- Korean 해요체, short and plain. A button says what it does ("BibTeX 복사", "다시 찾기"); the same action
  keeps the same word across the app.
- **Rule: errors say what happened and what to do next**, and "couldn't ask" stays distinct from "not found"
  (principle 7): "dblp에 연결하지 못했어요" is not "찾지 못했어요".
- Empty states invite the next step ("arXiv 주소나 DOI를 붙여 넣어 보세요") instead of saying "nothing".
- Every AI result names its source ("codex · ChatGPT 요금제"); page citations are written `[p.N]` and are
  clickable.
- Numbers and dates follow the user's locale; citation keys, DOIs and BibTeX are shown exactly, in mono.

## Components

- **Buttons.** Primary (Night fill) for the single main action; AI (Lamplight fill, dark text) for actions
  that call the AI; ghost (hairline) for everything else; icon buttons 30 px square for toolbars and rails.
  **Rule: every interactive element shows a visible focus ring** (2 px Mountain outline, 2 px offset) on
  keyboard focus, and its click target is at least 28 px tall.
- **Inputs.** Surface fill, hairline border, 6 px radius; focus turns the border Mountain with a soft ring.
- **Status badges.** Pill, caption size, soft fill with the strong colour as text: ok (DBLP 확인), preprint,
  warn, manual (outline). **Citation key chip**: mono, sunk fill, 4 px radius.
- **Notices.** Soft fill, 8 px radius, ui-sm text; warn variant for problems; a dashed outline for quiet
  information. One notice per problem, with the action in it.
- **Code blocks (BibTeX).** Sunk well, mono 12/1.5, 8 px radius, wraps long lines so the whole entry is
  visible; copying always copies the exact text.
- **Lists.** Rows separated by hairlines; hover shows a sunk fill and reveals row actions; the selected item
  uses the accent-soft fill.
- **Floating surfaces.** Popovers, menus and the selection menu: surface fill, hairline, lg radius, the
  shadow token, 4 px inner padding, rows 6 px radius.
- **Translation.** Reading the original stays the main thing; translation sits next to it.
  - *Selection translation becomes a note*: select and press `T`; the translation opens in the floating card,
    the source gets a lamplight underline and the note is kept with the paper. The card (also used by
    "explain") is dragged by its title bar and resized from its corner, stays inside the PDF area, and later
    ones open where it was left.
  - *Explanations are kept too*: each finished "explain" answer is saved with the paper and listed under
    Highlights (page, quote or "captured region", answer, which connection answered). Explained text gets the
    lightest mark, a dotted underline (hideable); clicking it, or explaining the same passage again, shows the
    saved answer instead of asking the AI, and the card's "explain again" replaces it.
  - *Translation view* (toolbar "번역" menu): original, translation in place (a translated PDF built by the
    server from cached paragraph translations, text set into the page so selection, search and links keep
    working) or hovered paragraph only. Fonts follow the translation's script.
  - *Term choice* (Settings): English in parentheses once, or key terms kept in English; plus a glossary.
  - *Whole paper as a file*: "Translate all" writes `translation.md` next to the PDF (principle 8).

## Do's and Don'ts

- Do keep the PDF the brightest surface and the chrome quiet.
- Do reserve Lamplight for the AI, Mountain for interaction, Night for the one primary action.
- Do pass AA contrast for every text colour on every surface, in both themes.
- Do set prose at 15 px / 1.65 within about 72 characters per line.
- Do draw structure with hairlines and surface steps; float only what floats.
- Do show a focus ring on everything focusable, and label every status with words.
- Do name the AI behind every result and keep "couldn't ask" apart from "not found".
- Don't add a second accent, a gradient, or brand colours of another product.
- Don't use text below 11 px, weights above 600, or all-caps tracked labels.
- Don't put shadows on in-flow cards, buttons or list rows.
- Don't invent a radius; use xs, sm, md, lg or full.
- Don't animate layout, lift or scale on hover, or ignore reduced motion.
- Don't hard-code a colour or size in a component: use the custom properties in `styles.css`.

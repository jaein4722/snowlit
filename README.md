<a id="readme-top"></a>

<div align="center">
  <img src="assets/banner.jpg" alt="Snowlit: read papers by a light you choose. A scholar reads by snowlight under the moon, with fireflies around.">
  <p>A local AI paper reader with exact BibTeX, for researchers who write in LaTeX.</p>
  <p>
    <a href="https://github.com/jaein4722/snowlit/releases"><img src="https://img.shields.io/github/v/release/jaein4722/snowlit?include_prereleases&style=flat-square" alt="Release"></a>
    <a href="https://github.com/jaein4722/snowlit/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/jaein4722/snowlit/release.yml?style=flat-square&label=build" alt="Build"></a>
    <img src="https://img.shields.io/badge/python-3.10%2B-111111?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/macOS-tested-111111?style=flat-square&logo=apple" alt="macOS tested">
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--or--later-blue?style=flat-square" alt="AGPL-3.0-or-later"></a>
  </p>
  <p>
    <a href="#install">Install</a>
    ·
    <a href="https://github.com/jaein4722/snowlit/issues">Report a Bug</a>
    ·
    <a href="https://github.com/jaein4722/snowlit/issues">Request a Feature</a>
    ·
    <a href="README.ko.md">한국어</a>
  </p>
</div>

> [!NOTE]
> **Snowlit is an early prototype (0.2).** It comes as a desktop app for macOS, Windows and Linux (or a Python
> package that runs in your browser), in Korean and English. It has been used mostly on macOS; Windows and Linux
> have passed automated checks and one Windows PC.

Snowlit runs on your own computer, keeps your papers as plain files in a folder you choose, and lights
them with the AI you already use: your ChatGPT plan, Claude, an API key or a local model. It is built
around two jobs:

- **Exact BibTeX, every time.** Bibliographic data comes from dblp, Crossref and arXiv, never from an
  AI, and every entry is rendered by code in one consistent style.
- **Help with hard papers.** Summaries, explanations, translation and questions over the whole paper,
  with page citations, on a reader that feels familiar if you have used other AI paper readers.

## Install

### Desktop app

Download the file for your system. The app fetches new versions itself and asks before restarting into them
(Settings → General).

- **macOS** (Apple silicon, macOS 14 or later): open [Snowlit-macos-arm64.dmg](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-macos-arm64.dmg) and drag
  Snowlit to Applications. The app is notarized by Apple.
- **Windows** (10 and 11, x64): the [installer](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-windows-x64-setup.exe) (per user, no admin rights) or the
  [portable zip](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-windows-x64-portable.zip). It isn't signed with a Windows certificate, so if
  "Windows protected your PC" appears, choose **More info → Run anyway**.
- **Linux** (x86_64): the [AppImage](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-linux-x86_64.AppImage) (make it executable; Ubuntu needs `libfuse2`)
  or the [.deb](https://github.com/jaein4722/snowlit/releases/latest/download/snowlit-linux-amd64.deb) (`sudo apt install ./snowlit-linux-amd64.deb`, Ubuntu 22.04 or later).

Checksums are in the release's `SHA256SUMS`.

### Python package (servers, MCP, development)

To run Snowlit on a server without a screen, or to use MCP (`snowlit mcp`), install it with
[uv](https://docs.astral.sh/uv/getting-started/installation/) (or `pipx install` with the same address):

```bash
uv tool install "git+https://github.com/jaein4722/snowlit#subdirectory=backend"
snowlit                     # starts Snowlit and opens it in your browser
```

The first screen walks you through connecting an AI and importing a paper. Run `snowlit` again any time:
if it is already running, it just opens the browser. Update with `uv tool upgrade snowlit`.

- Python 3.10 or later; the UI comes prebuilt, so Node.js is not needed.
- `snowlit --library <folder>` uses another library folder (default `~/SnowlitLibrary`);
  `snowlit --no-browser` starts without opening the browser. The `--library` and `--token` options and their
  `SNOWLIT_LIBRARY` and `SNOWLIT_TOKEN` environment variables apply only to that run, including when saving settings.
- To import from the browser, unzip [snowlit-extension.zip](https://github.com/jaein4722/snowlit/releases/latest/download/snowlit-extension.zip)
  and load it as an unpacked extension in Chrome (`chrome://extensions`, Developer mode, Load unpacked). Settings
  in Snowlit shows the same steps. It doesn't update by itself yet.
  Open a paper, click Snowlit, pick a folder and choose **Import and open**. You can also right-click
  a link or use `Alt+Shift+F` on the current page.
  The extension imports web pages only: for a PDF on your computer (a `file://` tab), use **Upload PDF** in Snowlit.
- The extension uses `http://localhost:8765` by default. HTTP is limited to `localhost` and `127.0.0.1`.
  For a remote server use its final HTTPS address in **Server settings**. Chrome asks for access to that
  host and to individual sites when you import direct PDFs. For a redirect, open the final PDF first.
  You can revoke a grant in Chrome's extension site access settings.
- The extension keeps your token for the browser session. Upgrading from a version that synced tokens
  removes the token from Chrome Sync. Re-enter it in **Server settings** when needed. A protected web
  reader may ask for its own sign-in. See [the store checklist](docs/CHROME_WEB_STORE.md).

## Building the desktop app

The desktop app's sources are in `desktop/`. It shows
the same UI in the system's own webview (no bundled browser) and it is the server. It starts Snowlit on the
configured port, or uses the one already running there. Quitting it stops only a server it started itself.
Browser tabs and the extension keep connecting to it as before. It updates itself from GitHub releases (it
asks before restarting; Settings can turn the check off). The macOS app needs an Apple silicon Mac with
macOS 14 or later; Windows gets a per-user installer (no admin rights) and uses the system's WebView2; Linux gets a
`.deb` and an AppImage (WebKitGTK 4.1). To build it you need Python 3.10+, Node.js and Rust
([rustup](https://rustup.rs)), and on Linux the WebKitGTK development packages (see `.github/workflows/ci.yml`):

```bash
cd desktop
npm install
npm run sidecar     # packages the server with PyInstaller into desktop/out/sidecar
npm run build       # in desktop/src-tauri/target/release/bundle: macos/Snowlit.app, nsis/*-setup.exe, deb/, appimage/
```

`npm run dev` starts the app without bundling it (with the server from `npm run sidecar`). To run the backend
sources instead, point it at a Python that has them installed (`pip install -e` in `backend/`):
`SNOWLIT_DESKTOP_PYTHON="$PWD/../backend/.venv/bin/python" npm run dev`. The server's log is in the app's log folder
(macOS: `~/Library/Logs/com.leejaein.Snowlit/server.log`, Windows: `%LOCALAPPDATA%\com.leejaein.Snowlit\logs`,
Linux: `~/.local/share/com.leejaein.Snowlit/logs`).

A build for other Macs needs a Python built for older macOS, such as python.org's installer or
`uv python install 3.15`. Homebrew's Python runs only on the macOS it was built on. `scripts/build_macos.py`
checks every bundled binary for macOS 14, signs it with your Developer ID and the hardened runtime, and
notarizes it with `--notarize`. For that, save your notary credentials once with
`xcrun notarytool store-credentials snowlit` (releases are signed and notarized by `release.yml` instead):

```bash
APPLE_SIGNING_IDENTITY="Developer ID Application: <name> (<team>)" \
  python3 desktop/scripts/build_macos.py --python ~/.local/share/uv/python/cpython-3.15.2-macos-aarch64-none/bin/python3.15
```

## Features

**Bibliography you can paste into a paper**
- Import by arXiv id or URL, DOI, PDF link or file; the Chrome extension imports the page you are on.
- Records are looked up in dblp (published versions first), Crossref and arXiv; only strong title and
  author matches are accepted, and unclear ones are shown to you instead.
- One house style with presets (Compact, Standard, Extended, Custom), Classic BibTeX accents that survive
  pdfLaTeX, protected acronyms in titles, checked against real BibTeX styles.
- Citation keys never change once set, even when a preprint is upgraded to its published version.
- Bring the `.bib` you already cite from: Snowlit shows what each entry would become (new and found, new and
  kept as written, already in the library under the same or another key, conflicts), keeps your citation keys,
  and never renames a key unless you ask.
- Folders, trash, and `.bib` export of a folder or the whole library. Check several papers to trash, file,
  export or restore them at once.

**Reading help**
- If a PDF fails to open, the reader distinguishes viewer startup problems, missing or invalid files,
  password errors and server failures. You can still use the paper's bibliography.
- 3-line and detailed summaries, and questions over the whole paper with `[p.N]` page citations.
- Explain or translate a selection (both are kept with the paper), see each paragraph's translation on hover, or
  translate the whole paper into a Markdown file next to the PDF. Capture a figure or table and ask about it.
- AI highlights of contributions, methods, results and limitations, kept only if found in the text.
- Citation cards: click `[12]` in the text to see the verified reference, copy its BibTeX or add it to
  your library. Hover links to preview figures, sections and equations.
- Equations: hover a display equation and press **fx** for editable LaTeX with a live preview.

**Your own AI**
- Sign in with ChatGPT (uses your Plus or Pro plan), Claude Code CLI, Anthropic API, OpenRouter, or any
  OpenAI-compatible endpoint such as Ollama, vLLM or LM Studio. Choose one per feature.
- Every answer says which connection and model wrote it. Click that line to run the summary, highlights or an
  explanation again with another model, for this paper only, or to pick the model for this paper's questions.
  Your settings stay as they are.
- Optional Decision API (off by default): OpenRouter Decisions (Jev, Gemini Decision 1 and others) or OpenAI
  Decisions (`gpt-6-luna`) can rate an unclear dblp match or a possible published version, and route chat
  questions to a lighter or stronger connection. It answers with a probability only: a record is accepted only if
  its authors and identifiers check out, and nothing it says is written into your BibTeX.
  With it on, the BibTeX panel and the library list show "Check needed" where you can decide: for a match code
  settled on by title, "Check with <model>" or "Keep as is"; when several dblp records could be the paper, the
  list of them with "Use" and "Let <model> decide". Two settings (off by default) let it check every match, or
  choose among several, automatically. A match by the paper's own DOI or arXiv id is never asked about.
  A record you chose (Use, Keep as is, or a pick you asked the model for) stays when you look the paper up again,
  like the citation key; a different find is only offered in the list. "Look up again from scratch" drops it.
- `snowlit mcp` lets coding agents such as Claude Code or Codex search, read and summarise your library.

## Your data

- Everything stays on your computer. Each paper is a folder with plain JSON and its PDF, so the library
  can live in a Google Drive, Dropbox or iCloud folder and sync between computers.
- Only your chosen AI and the bibliographic sources (dblp, Crossref, arXiv) receive data. There is no
  account, server or analytics.
- Settings are stored outside the library, in the system's place for app settings (macOS
  `~/Library/Application Support/Snowlit`, Windows `%APPDATA%\Snowlit`, Linux `~/.config/snowlit`); API keys and
  sign-ins go to the system's secret store (Keychain, Credential Manager, Secret Service; a `secrets.json` readable
  only by you where there is none). The token usage log (`usage.jsonl`, totals in Settings → Token usage) is kept there
  too. None of it is synced. An older `~/.config/snowlit` is copied once and left as
  it was.
- **AI never writes bibliographic data.** Requests to change it are refused before any model is called,
  bibliographic files have a single writer in the code, and agents connected over MCP get no tool to edit
  them. See [docs/BIB_GUARDRAILS.md](docs/BIB_GUARDRAILS.md).

## Use with AI agents

```bash
uv tool install --force "snowlit[mcp] @ git+https://github.com/jaein4722/snowlit#subdirectory=backend"
claude mcp add snowlit -- "$(which snowlit)" mcp       # e.g. Claude Code; Snowlit must be running
```

Agents get tools to search the library, read a paper by page, copy BibTeX, list a paper's references and
build a paper card (metadata, BibTeX, summaries, highlights). Tools that use your AI run only when asked.

## FAQ

<details>
<summary>How is this different from Zotero, or from AI paper readers?</summary>

Zotero is a full reference manager; AI paper readers help you read. Snowlit sits in between for people
who write in LaTeX: it reads with the AI you choose and produces BibTeX you can trust without fixing it
by hand, from a library that is just files on your disk.
</details>

<details>
<summary>Is it allowed to use my ChatGPT plan here?</summary>

Snowlit uses OpenAI's documented *Sign in with ChatGPT* flow for local and open-source apps and the public
Responses API. Usage counts toward your plan; you can set a limit for the app in ChatGPT's usage
settings.
</details>

<details>
<summary>What does it cost?</summary>

Snowlit itself is free. AI usage is billed by whichever service you connect; with a ChatGPT plan there is
no extra charge. Bibliographic lookups are free.
</details>

<details>
<summary>Can I run it on a home server and read from other devices?</summary>

Yes: `snowlit --host 0.0.0.0 --token <long-random-string>` (a token is required off localhost), or the
Dockerfile in `backend/`. Keep it behind a VPN such as Tailscale or an HTTPS reverse proxy.
</details>

## Why "Snowlit"?

The name means "lit by snow". It comes from the Korean idiom 형설지공 (螢雪之功), "the merit of firefly
and snow", after two poor scholars of ancient China: Che Yin, who read by the light of fireflies, and Sun
Kang, who read by snowlight on winter nights. Snow does not shine on its own; it brightens with light it
borrows. Snowlit has no AI of its own either: it lights your papers with the AI you choose, quietly, on
your own computer.

## Roadmap and contributing

See [docs/ROADMAP.md](docs/ROADMAP.md) for what is next (desktop app, English UI, more platforms) and
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for building, testing and releasing. Issues and pull requests
are welcome: [CONTRIBUTING.md](CONTRIBUTING.md) says how to send one. Report security problems privately
([SECURITY.md](SECURITY.md)). Release notes are in [CHANGELOG.md](CHANGELOG.md).

## License

Distributed under the GNU Affero General Public License v3.0 or later. See [LICENSE](LICENSE).

## Acknowledgements

[dblp](https://dblp.org), [Crossref](https://www.crossref.org) and [arXiv](https://arxiv.org) for open
bibliographic data; [PDF.js](https://mozilla.github.io/pdf.js/), [PyMuPDF](https://pymupdf.readthedocs.io),
[KaTeX](https://katex.org) and [FastAPI](https://fastapi.tiangolo.com).

<p align="right">(<a href="#readme-top">back to top</a>)</p>

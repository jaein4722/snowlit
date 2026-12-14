# Development

Snowlit is a Python server (FastAPI, PyMuPDF) that serves a React UI, plus a Chrome extension.
Read [AGENTS.md](../AGENTS.md) first: it holds the principles, the invariants (especially for
bibliographic data) and the conventions. [ARCHITECTURE.md](ARCHITECTURE.md) describes the pieces and
[ROADMAP.md](ROADMAP.md) what comes next.

## Layout

```
backend/     Python server (FastAPI). The built UI is committed in backend/snowlit/web
frontend/    UI source (React + PDF.js). Only needed to change the UI
extension/   Chrome extension (Manifest V3)
docs/        architecture, roadmap, the BibTeX spec and decisions
```

## Setup

```bash
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,mcp]"
pytest -q                                   # offline: every network call is mocked
snowlit --port 8765                         # http://localhost:8765
```

```bash
cd frontend && npm ci
npm run dev                                 # UI on :5173, /api proxied to :8765
npm run build                               # type-checks, then writes backend/snowlit/web
```

After changing anything in `frontend/src`, run `npm run build` and commit `backend/snowlit/web` with it:
`pip install` serves the committed build, so users never need Node.js.

## Branches and pull requests

GitHub Flow: one short-lived branch per change (`feat/`, `fix/`, `chore/`, `docs/`) from `origin/main`, a pull
request into `main`, and a separate worktree per branch when work runs in parallel. Branch rules, the commit
style and the pull request format are in [AGENTS.md](../AGENTS.md#development-strategy); outside contributors
start with [CONTRIBUTING.md](../CONTRIBUTING.md).

## Conventions in short

- User-facing text lives in locale files (`frontend/src/locales/`, `backend/snowlit/locales/`,
  `extension/_locales/`); `tests/test_i18n.py` fails on hard-coded text.
- Every new backend behaviour gets a pytest test; never hit the network in tests.
- Bibliographic data is written only by `backend/snowlit/bib/bib_store.py` (see
  [BIB_GUARDRAILS.md](BIB_GUARDRAILS.md)).
- Commit messages are one short imperative subject line.

## Tests on GitHub

`.github/workflows/ci.yml` runs on pull requests, by hand, and before every release (not on pushes to
`main`). A pull request runs only the jobs its files can affect; by hand or from a release, every job runs.

| Job | What it checks | Runs on a pull request that changes |
| --- | --- | --- |
| backend | pytest on Ubuntu (Python 3.10, 3.15), macOS (3.15), Windows (3.10, 3.15) | `backend/` |
| frontend build | `npm ci && npm run build` leaves `backend/snowlit/web` unchanged | `frontend/`, `backend/snowlit/web/` |
| Chrome extension | `node --test tests/extension.test.mjs` | `extension/`, `tests/extension.test.mjs` |
| desktop app | packaged on macOS, Windows and Linux, installed and run | `desktop/`, `backend/snowlit/`, `backend/pyproject.toml` |
| versions agree | the six version fields match | always |

A change to `ci.yml` or `.github/actions/` runs every job. Documentation and the website (`site/`) run only
"versions agree".

## Releases

A tag is a release.

1. Bump the version in `backend/pyproject.toml`, `frontend/package.json` and `extension/manifest.json`.
2. Add a `## <version> - <YYYY-MM-DD>` section to [CHANGELOG.md](../CHANGELOG.md).
3. Push a `v<version>` tag.

`.github/workflows/release.yml` runs the tests, builds the wheel, the sdist and the extension zip, builds the
desktop apps once and installs and runs those same files (`.github/actions/desktop-smoke`, which pull requests
use on their unsigned build), and
publishes a GitHub release with the changelog section as notes (marked Latest, never a pre-release: `releases/latest` skips them). Running the
workflow by hand is a dry run: the files are uploaded as a workflow artifact and nothing is published.

## Agents

`snowlit mcp` exposes the library to coding agents over MCP (see the README). If you develop with a coding
agent, point it at [AGENTS.md](../AGENTS.md); with Claude Code, keep commit attribution off in your local
`.claude/settings.json` (`.claude/` is not part of the repository).

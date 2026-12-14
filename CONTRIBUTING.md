# Contributing to Snowlit

Thanks for helping. Bug reports, fixes, translations and features are all welcome. This page covers how to
send a change. [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) covers setup and builds, and [AGENTS.md](AGENTS.md)
holds the principles and invariants that decide trade-offs.

By taking part you agree to the [code of conduct](CODE_OF_CONDUCT.md). Report security problems privately (see
[SECURITY.md](SECURITY.md)), not in a public issue.

## Before you start

- For a bug, open an issue with your OS, the Snowlit version (shown in Settings, or `uv tool list` for the
  Python package), how you run it (desktop app, `snowlit` server, extension) and the steps that show it. Leave
  out papers, keys and tokens.
- For a larger feature, open an issue first and describe it, so we can agree on the approach before you write
  it. A small fix can go straight to a pull request.
- Read the principles in [AGENTS.md](AGENTS.md#principles). Two of them reject changes most often:
  - **Snowlit stays light.** No background work, bundled models or databases by default; a heavy feature is
    opt-in.
  - **No AI in bibliographic data.** BibTeX comes from dblp, Crossref and arXiv through code. Summaries, chat
    and model output never go into a record (see [docs/BIB_GUARDRAILS.md](docs/BIB_GUARDRAILS.md)).

## Making a change

1. Fork the repository and create a branch from `main`: `feat/<topic>`, `fix/<topic>`, `chore/<topic>` or
   `docs/<topic>`. One topic per branch.
2. Set up as in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#setup) (Python 3.10 or later, Node.js 22 for the UI).
3. Make the change, with these in mind:
   - **Tests run offline.** Every new backend behaviour gets a pytest test, with the network mocked (see
     `backend/tests/`).
   - **No hard-coded UI text.** User-facing strings go in the locale files, Korean and English together:
     `frontend/src/locales/`, `backend/snowlit/locales/`, `extension/_locales/`. `tests/test_i18n.py` checks it.
   - **The built UI is committed.** After a change in `frontend/src`, run `npm run build` and commit
     `backend/snowlit/web` with it.
   - **Code, comments, commits and docs are in English.**
4. Run the local checks for what you changed:

   | You changed | Run |
   | --- | --- |
   | `backend/` | `cd backend && python -m pytest -q` |
   | `frontend/` | `cd frontend && npm run build`, then commit `backend/snowlit/web` |
   | `extension/` | `node --test tests/extension.test.mjs` |
   | `desktop/` | `cd desktop && npm run sidecar && npm run build` if you have Rust; otherwise CI builds it |
   | docs, `site/` | open the changed page and read it |

5. Commit with a short imperative subject line ("Fix the citation key after a rename"). Add a line or two of
   body only when the reason isn't obvious from the change.
6. Open a pull request into `main`. The template asks for a summary, what changed, what you tested, and
   anything a reviewer should check by hand. CI runs only the checks your files can affect.

Pull requests are squash-merged, so the title becomes the commit on `main`. Write it like a commit subject:
imperative, sentence case, no type prefix.

## Translations

The UI is in Korean and English. To fix a translation, edit the language's locale files. Korean is the
reference, and every language file has the same keys and placeholders. To add a language, open an issue first,
because the language list, the settings screen and the tests need a change too.

## License

Snowlit is licensed under the [AGPL-3.0](LICENSE). By sending a pull request you agree that your contribution
is licensed under it too. Don't include code you can't license that way, and say where any ported or adapted
code comes from.

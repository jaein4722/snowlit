# Security

Snowlit runs a local server that holds your API keys, your ChatGPT sign-in and a server token, and it reads
PDFs and pages from the web. If you find a way to get at those from outside, to reach the server without its
token, or to run code through a PDF, a page or an imported file, please report it privately.

## Reporting a vulnerability

Use GitHub's private reporting: the repository's **Security** tab → **Report a vulnerability**. Only the
maintainer sees the report. Please don't open a public issue or pull request for it.

Include the Snowlit version, how you run it (desktop app, `snowlit` server with or without `--host`, the
extension), and the steps that show the problem. Leave out real keys, tokens and papers.

You'll get an answer within a week. A confirmed problem is fixed in a release, credited to you in the changelog
if you like, and published as an advisory once the fix is out.

## Supported versions

Fixes go into the latest release only. Update the app (it updates itself unless you turned that off) or
`uv tool upgrade snowlit` for the Python package.

## Scope

In scope: the Snowlit server, desktop app, web UI, MCP server and Chrome extension in this repository.
Not in scope: the AI providers, dblp, Crossref, arXiv and other services Snowlit talks to; report those to
them.

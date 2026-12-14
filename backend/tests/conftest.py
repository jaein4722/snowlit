"""Shared test setup: secrets go to the file fallback, never to this machine's keychain; the usage log to a
temporary folder; messages in Korean."""
import pytest


@pytest.fixture(autouse=True)
def _secret_file(monkeypatch, tmp_path):
    from snowlit import i18n, secret_store, usage
    monkeypatch.setattr(usage, "PATH_OVERRIDE", tmp_path / "usage.jsonl")  # never this machine's usage log
    monkeypatch.setattr(usage, "_folded_for", None)
    i18n.set_language("ko")
    monkeypatch.setenv("SNOWLIT_SECRET_STORE", "file")
    secret_store._reset()
    yield
    secret_store._reset()


@pytest.fixture(autouse=True)
def _paced_without_waiting():
    """Requests to arXiv / Crossref / dblp are paced (bib/pacing.py): tests run on a fake clock that the waits advance,
    so nothing really sleeps. `waits` records every wait, by service."""
    from snowlit.bib import pacing
    clock = {"t": 1000.0, "waits": []}

    def fake(pacer, name):
        pacer.reset()
        pacer.clock = lambda: clock["t"]

        async def sleep(s):
            clock["waits"].append((name, s))
            clock["t"] += s
        pacer.sleep = sleep
    fake(pacing.ARXIV, "arxiv")
    fake(pacing.CROSSREF, "crossref")
    fake(pacing.BIB_IMPORT, "bib_import")
    fake(pacing.DBLP, "dblp")
    yield clock
    for p in (pacing.ARXIV, pacing.CROSSREF, pacing.BIB_IMPORT, pacing.DBLP):
        p.reset()

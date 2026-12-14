"""Code that asks a source and then saves: the paper is read again under its lock when the answer arrives, only the
answer is applied, and a paper gone meanwhile is not brought back (cross-review C3: a key renamed during a
published-version check was reverted and its key_history erased)."""
import asyncio
import json

import pytest

from snowlit import service
from snowlit.bib import bib_store
from snowlit.bib.resolver import PublishedCheck, Resolved, Resolver
from snowlit.storage import Library
from tests.test_identity import CFG, GAN_AUTHORS, preprint_with_published

CHECK = PublishedCheck("confirmed", "vor", {"dblp_key": "conf/nips/GoodfellowPMXWOCB14", "title": "GAN"}, (), 2.0)
NIPS = {"type": "inproceedings", "title": "Generative Adversarial Nets", "authors": GAN_AUTHORS, "year": "2014",
        "booktitle": "NIPS", "dblp_key": "conf/nips/GoodfellowPMXWOCB14", "source": "dblp"}


def run(coro):
    return asyncio.run(coro)


def while_asking(monkeypatch, name: str, during, answer):
    """Replace Resolver.<name> with a call that runs `during()` (the user acting meanwhile), then answers."""
    async def fake(self, *a, **kw):
        during()
        return answer
    monkeypatch.setattr(Resolver, name, fake)


def renamed(L: Library, pid: str):
    return lambda: bib_store.rename_key(L, pid, "renamedMeanwhile")


def assert_rename_kept(L: Library, pid: str):
    b = L.get(pid)["bib"]
    assert b["key"] == "renamedMeanwhile" and b["key_history"], b.get("key_history")
    assert "renamedMeanwhile" in b["raw"]


def test_a_key_renamed_during_a_published_version_check_stays(tmp_path, monkeypatch):
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]
    while_asking(monkeypatch, "published_version", renamed(L, pid), CHECK)
    run(service.check_upgrade(L, CFG, pid))
    assert_rename_kept(L, pid)
    assert L.get(pid)["bib"]["published"]["target"]["dblp_key"] == CHECK.target["dblp_key"]  # the answer went in


def test_a_check_for_identifiers_changed_meanwhile_is_dropped(tmp_path, monkeypatch):
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]
    while_asking(monkeypatch, "published_version",
                 lambda: bib_store.set_identifiers(L, L.get(pid), source="user", arxiv_id="1701.07875"), CHECK)
    run(service.check_upgrade(L, CFG, pid))
    assert not L.get(pid)["bib"].get("published")  # cleared by the change, not refilled with the old answer


def test_a_paper_trashed_during_a_check_is_not_brought_back(tmp_path, monkeypatch):
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]
    while_asking(monkeypatch, "published_version", lambda: L.delete_paper(pid), CHECK)
    with pytest.raises(KeyError):
        run(service.check_upgrade(L, CFG, pid))
    assert not L.pdir(pid).exists()
    assert json.loads((tmp_path / "trash" / pid / "bib.json").read_text(encoding="utf-8"))["published"]["target"]["doi"]


def test_a_key_renamed_while_the_published_record_is_fetched_stays(tmp_path, monkeypatch):
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]  # target: a DOI
    rec = {"type": "inproceedings", "title": "Paper A published", "authors": GAN_AUTHORS, "year": "2014",
           "booktitle": "Conf", "doi": "10.5555/paper-a", "source": "crossref"}
    while_asking(monkeypatch, "crossref_record", renamed(L, pid), rec)
    run(service.apply_published(L, CFG, pid))
    assert_rename_kept(L, pid)
    assert L.get(pid)["bib"]["record"]["doi"] == "10.5555/paper-a"


def test_a_published_version_rechecked_while_its_record_is_fetched_is_not_applied(tmp_path, monkeypatch):
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]
    other = PublishedCheck("confirmed", "vor", {"doi": "10.5555/other", "title": "Other"}, (), 3.0)
    while_asking(monkeypatch, "crossref_record",
                 lambda: bib_store.record_published(L, L.get(pid), other), {"title": "x"})
    with pytest.raises(ValueError):
        run(service.apply_published(L, CFG, pid))
    assert L.get(pid)["bib"]["is_preprint"]  # the entry is unchanged


def test_a_key_renamed_while_a_dblp_record_is_fetched_stays(tmp_path, monkeypatch):
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]
    res = Resolved(NIPS, "dblp", "https://dblp.org/rec/conf/nips/GoodfellowPMXWOCB14")
    while_asking(monkeypatch, "_dblp_resolved", renamed(L, pid), res)
    run(service.apply_dblp_key(L, CFG, pid, NIPS["dblp_key"]))
    assert_rename_kept(L, pid)
    assert L.get(pid)["bib"]["record"]["dblp_key"] == NIPS["dblp_key"]


def test_a_dblp_record_picked_for_earlier_identifiers_is_not_taken(tmp_path, monkeypatch):
    """Accepting a candidate or an alternate: the identifiers changed while its record was fetched, so the record
    was picked for another paper and is not applied."""
    from tests.test_bib_store import resolved
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]
    before = L.get(pid)["bib"]["record"]

    async def fetch(self, key, corr):
        bib_store.set_identifiers(L, L.get(pid), source="user", title="Different paper", arxiv_id="1701.07875")
        return resolved()
    monkeypatch.setattr(Resolver, "_dblp_resolved", fetch)
    with pytest.raises(ValueError):
        asyncio.run(service.apply_dblp_key(L, CFG, pid, "conf/iccv/KirillovMRMRGXW23", client=object()))
    m = L.get(pid)
    assert m["bib"]["record"] == before and m["id_title"] == "Different paper"


def test_check_all_does_not_use_arxiv_data_fetched_for_earlier_identifiers(tmp_path, monkeypatch):
    """The arXiv batch is chosen from the list as it was; an arXiv id changed during the batch request means its
    answer is about the old preprint, so arXiv is asked again for the paper as it is now."""
    from unittest.mock import AsyncMock
    L = Library(tmp_path)
    pid = preprint_with_published(L)["id"]
    asked_single = []

    async def batch(self, ids):
        bib_store.set_identifiers(L, L.get(pid), source="user", arxiv_id="1701.07875")
        return {ids[0]: {"journal_ref": "Old paper accepted by Old Journal", "title": "Old paper"}}

    async def single(self, arxiv_id):
        asked_single.append(arxiv_id)
        return {"title": "Wasserstein GAN"}
    monkeypatch.setattr(Resolver, "arxiv_meta_many", batch)
    monkeypatch.setattr(Resolver, "arxiv_meta", single)
    monkeypatch.setattr(Resolver, "find_published", AsyncMock(return_value=None))
    monkeypatch.setattr(Resolver, "_crossref_relations", AsyncMock(return_value=[]))
    asyncio.run(service.check_all_upgrades(L, CFG, client=object()))
    pub = L.get(pid)["bib"]["published"]
    assert "Old Journal" not in json.dumps(pub)
    assert asked_single == ["1701.07875"] and pub["of"]["arxiv_id"] == "1701.07875"

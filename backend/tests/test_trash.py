"""Deleting a paper moves it to the trash; it can be restored, and is purged after 30 days."""
import time

import pytest

from snowlit.bib import bib_store
from snowlit.bib.resolver import Resolved
from snowlit.storage import Library, atomic_write_json
from tests.test_bib_store import CFG, REC


def test_delete_restore_and_purge(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "Segment Anything", "arxiv_id": "2304.02643"}, b"%PDF-1.4 x")
    bib_store.apply_resolved(L, CFG, p, Resolved(dict(REC), "dblp", "u"))
    key = L.get(p["id"])["bib"]["key"]
    L.delete_paper(p["id"])
    assert L.papers() == [] and L.find_duplicate(arxiv_id="2304.02643") is None
    t = L.trashed()
    assert [x["id"] for x in t] == [p["id"]] and t[0]["bib"]["key"] == key and t[0]["trashed_at"] > 0
    back = L.restore_paper(p["id"])
    assert back["bib"]["key"] == key and back["arxiv_id"] == "2304.02643" and L.trashed() == []
    assert (L.pdir(p["id"]) / "paper.pdf").exists() and not (L.pdir(p["id"]) / "trashed.json").exists()
    L.delete_paper(p["id"])
    atomic_write_json(tmp_path / "trash" / p["id"] / "trashed.json", {"at": time.time() - 31 * 86400})
    assert L.purge_trash() == 1 and not (tmp_path / "trash" / p["id"]).exists()


def test_purge_one_now_and_permanent_delete(tmp_path):
    L = Library(tmp_path)
    a = L.create_paper({"title": "a"}, None)["id"]
    b = L.create_paper({"title": "b"}, None)["id"]
    L.delete_paper(a)
    assert L.purge_trash() == 0  # recent: kept
    assert L.purge_trash(a) == 1 and L.trashed() == []
    L.delete_paper(b, permanent=True)
    assert L.trashed() == [] and not L.pdir(b).exists()


def test_restore_never_overwrites(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "a"}, None)["id"]
    L.delete_paper(pid)
    (tmp_path / "papers" / pid).mkdir()
    atomic_write_json(tmp_path / "papers" / pid / "meta.json", {"id": pid, "title": "other"})
    with pytest.raises(ValueError):
        L.restore_paper(pid)


def test_trash_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    pid = server.lib().create_paper({"title": "x"}, None)["id"]
    assert tc.delete(f"/api/papers/{pid}").json()["ok"]
    assert [p["id"] for p in tc.get("/api/trash").json()] == [pid] and tc.get("/api/papers").json() == []
    assert tc.post(f"/api/trash/{pid}/restore").json()["id"] == pid
    tc.delete(f"/api/papers/{pid}")
    tc.delete(f"/api/trash/{pid}")
    assert tc.get("/api/trash").json() == [] and tc.get("/api/papers").json() == []
    server._state.clear()


@pytest.mark.parametrize("marker", [None, "{", "{}", "[]", '{"at": null}', '{"at": "old"}', '{"at": false}'])
def test_automatic_purge_requires_a_readable_timestamp(tmp_path, marker):
    lib = Library(tmp_path)
    pid = lib.create_paper({}, None)["id"]
    lib.delete_paper(pid)
    clock = tmp_path / "trash" / pid / "trashed.json"
    if marker is None:
        clock.unlink()
    else:
        clock.write_text(marker, encoding="utf-8")
    assert lib.purge_trash() == 0
    assert lib.trashed()[0]["id"] == pid
    assert lib.purge_trash(pid) == 1

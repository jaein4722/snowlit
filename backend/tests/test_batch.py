"""Bulk actions on several papers: one request, one result, per-paper failures listed."""
import json
import threading

import pytest

from snowlit.bib import bib_store
from snowlit.bib.resolver import Resolved
from snowlit.storage import atomic_write_json
from tests.test_bib_store import CFG, REC


@pytest.fixture
def tc(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    yield TestClient(server.app, base_url="http://localhost")
    server._state.clear()


def _lib():
    from snowlit import server
    return server.lib()


def _batch(tc, action, ids, folder=None):
    r = tc.post("/api/papers/batch", json={"action": action, "ids": ids, "folder": folder})
    assert r.status_code == 200, r.text
    return r.json()


def test_trash_restore_and_purge_several(tc):
    L = _lib()
    a, b, c = (L.create_paper({"title": t}, None)["id"] for t in "abc")
    assert _batch(tc, "trash", [a, b]) == {"ok": [a, b], "skipped": [], "failed": [], "renamed": []}
    assert [p["id"] for p in tc.get("/api/papers").json()] == [c]
    assert {p["id"] for p in tc.get("/api/trash").json()} == {a, b}
    assert _batch(tc, "restore", [a, b])["ok"] == [a, b] and tc.get("/api/trash").json() == []
    _batch(tc, "trash", [a, b, c])
    assert _batch(tc, "purge", [a, c]) == {"ok": [a, c], "skipped": [], "failed": [], "renamed": []}
    assert [p["id"] for p in tc.get("/api/trash").json()] == [b]
    assert not L.pdir(a).exists() and not (L.root / "trash" / a).exists()


def test_partial_failure_does_not_stop_the_rest(tc):
    L = _lib()
    a, b = (L.create_paper({"title": t}, None)["id"] for t in "ab")
    old = L.create_paper({"title": "old"}, None)["id"]
    _batch(tc, "trash", [old])
    res = _batch(tc, "trash", ["p_missing0000", a, "../etc", "", a, b])
    assert res["ok"] == [a, b]  # duplicates counted once
    assert res["skipped"] == ["p_missing0000", "../etc", ""] and res["failed"] == []
    # a bad or empty id never purges anything else (purge_trash("") would empty the old trash)
    res = _batch(tc, "purge", ["", "p_missing0000", a])
    assert res["ok"] == [a] and len(res["skipped"]) == 2
    assert {p["id"] for p in tc.get("/api/trash").json()} == {old, b}
    # restoring a paper that is not in the trash fails alone
    res = _batch(tc, "restore", [b, "p_missing0000"])
    assert res["ok"] == [b] and res["skipped"] == ["p_missing0000"]


def test_add_and_remove_folder(tc):
    L = _lib()
    a, b = (L.create_paper({"title": t}, None)["id"] for t in "ab")
    f = L.create_folder("Reading")["id"]
    g = L.create_folder("Other")["id"]
    L.save_meta(L.get(a) | {"folders": [g]})
    res = _batch(tc, "add_folder", [a, b, "p_missing0000"], f)
    assert res["ok"] == [a, b] and res["skipped"] == ["p_missing0000"]
    assert L.get(a)["folders"] == [g, f] and L.get(b)["folders"] == [f]
    L.save_meta(L.get(a) | {"folders": [f, g]})
    stamp = (L.pdir(a) / "meta.json").read_bytes()
    assert _batch(tc, "add_folder", [a], f)["ok"] == [a] and L.get(a)["folders"] == [f, g]  # no duplicate
    assert (L.pdir(a) / "meta.json").read_bytes() == stamp  # already there: not rewritten
    assert {p["id"] for p in tc.get(f"/api/papers?folder={f}").json()} == {a, b}
    assert _batch(tc, "remove_folder", [a, b], f)["ok"] == [a, b]
    assert L.get(a)["folders"] == [g] and L.get(b)["folders"] == []


def test_bad_action_or_folder_is_refused_whole(tc):
    L = _lib()
    a = L.create_paper({"title": "a"}, None)["id"]
    assert tc.post("/api/papers/batch", json={"action": "explode", "ids": [a]}).status_code == 400
    assert tc.post("/api/papers/batch", json={"action": "add_folder", "ids": [a], "folder": "f_nope"}).status_code == 404
    assert tc.post("/api/papers/batch", json={"action": "add_folder", "ids": [a]}).status_code == 404
    assert L.get(a)["folders"] == []


def test_folder_changes_leave_bib_files_alone(tc):
    L = _lib()
    p = L.create_paper({"title": "Segment Anything", "arxiv_id": "2304.02643"}, None)
    bib_store.apply_resolved(L, CFG, p, Resolved(dict(REC), "dblp", "u"))
    d = L.pdir(p["id"])
    before = {n: (d / n).read_bytes() for n in ("bib.json", "identity.json")}
    f = L.create_folder("F")["id"]
    _batch(tc, "add_folder", [p["id"]], f)
    _batch(tc, "remove_folder", [p["id"]], f)
    assert {n: (d / n).read_bytes() for n in before} == before


def test_export_by_ids(tc):
    L = _lib()
    keys = {}
    for t, arx in (("One", "2301.00001"), ("Two", "2301.00002"), ("Three", "2301.00003")):
        p = L.create_paper({"title": t, "arxiv_id": arx}, None)
        bib_store.apply_resolved(L, CFG, p, Resolved(dict(REC) | {"title": t}, "dblp", "u"))
        keys[p["id"]] = L.get(p["id"])["bib"]["key"]
    bare = L.create_paper({"title": "no bib"}, None)["id"]
    ids = list(keys)
    whole = tc.get("/api/export.bib").text
    picked = tc.get("/api/export.bib", params={"ids": ",".join([ids[0], ids[2], bare])})
    assert picked.status_code == 200 and "attachment" in picked.headers["content-disposition"]
    assert picked.text.count("\n@") + picked.text.startswith("@") == 2
    for i in (ids[0], ids[2]):
        entry = L.get(i)["bib"]["raw"].strip()
        assert entry in picked.text and entry in whole
    assert L.get(ids[1])["bib"]["raw"].strip() not in picked.text
    assert tc.get("/api/export.bib", params={"ids": ""}).text == ""


@pytest.mark.parametrize("action", ["trash", "add_folder", "remove_folder"])
def test_a_paper_trashed_meanwhile_is_skipped_not_recreated(tc, action):
    L = _lib()
    a, b = (L.create_paper({"title": t}, None)["id"] for t in "ab")
    f = L.create_folder("F")["id"]
    L.delete_paper(b)  # another window trashed it; this selection still has it
    res = _batch(tc, action, [a, b], f)
    assert res["ok"] == [a] and res["skipped"] == [b] and res["failed"] == []
    assert not L.pdir(b).exists() and L.trashed()[0]["folders"] == []


def test_folder_change_does_not_lose_a_concurrent_edit(tc, monkeypatch):
    """The read, change and save of each paper happen under its lock: an edit in between waits its turn."""
    L = _lib()
    a = L.create_paper({"title": "a"}, None)["id"]
    f = L.create_folder("F")["id"]
    get, other = L.get, []

    def edit_tags():
        with L.locked(a):
            meta = get(a)
            meta["tags"] = ["read"]
            L.save_meta(meta)

    def get_then_race(pid):
        meta = get(pid)
        if not other:  # another request edits the same paper right after the batch read it
            other.append(threading.Thread(target=edit_tags))
            other[0].start()
            other[0].join(0.3)
        return meta

    monkeypatch.setattr(L, "get", get_then_race)
    assert _batch(tc, "add_folder", [a], f)["ok"] == [a]
    other[0].join(5)
    monkeypatch.undo()
    meta = L.get(a)
    assert meta["folders"] == [f] and meta["tags"] == ["read"]


@pytest.mark.parametrize("action", ["trash", "add_folder"])
def test_read_only_paper_refuses_the_whole_action_first(tc, action):
    L = _lib()
    a, b = (L.create_paper({"title": t}, None)["id"] for t in "ab")
    f = L.create_folder("F")["id"]
    bib = L.pdir(b) / "bib.json"
    data = json.loads(bib.read_text(encoding="utf-8"))
    bib.chmod(0o644)
    bib.write_text(json.dumps(data | {"version": 99}), encoding="utf-8")  # written by a newer Snowlit on another machine
    r = tc.post("/api/papers/batch", json={"action": action, "ids": [a, b], "folder": f})
    assert r.status_code == 409 and "99" in r.json()["detail"]
    assert L.pdir(a).exists() and L.get(a)["folders"] == [] and L.trashed() == []


def test_read_only_library_refuses_bulk_actions(tc):
    L = _lib()
    a = L.create_paper({"title": "a"}, None)["id"]
    (L.root / "library.json").write_text(json.dumps({"format": 999}), encoding="utf-8")
    r = tc.post("/api/papers/batch", json={"action": "trash", "ids": [a]})
    assert r.status_code == 409 and "999" in r.json()["detail"]
    assert L.pdir(a).exists()


def test_batch_body_must_be_json(tc):
    L = _lib()
    a = L.create_paper({"title": "a"}, None)["id"]
    body = json.dumps({"action": "trash", "ids": [a]})
    r = tc.post("/api/papers/batch", content=body, headers={"content-type": "text/plain"})
    assert r.status_code == 415 and L.pdir(a).exists()


def _trash_with_taken_key(L, key):
    """A trashed paper whose key another paper took (an older library or a synced copy): restoring re-keys it."""
    a, b = (L.create_paper({}, None) for _ in range(2))
    for p, k in ((a, key), (b, key + "x")):
        bib_store.apply_paste(L, {}, p, bib_store.UserPaste(f"@misc{{{k}, title={{A}}}}", True))
    L.delete_paper(a["id"])
    bib_store.rename_key(L, b["id"], key + "b")
    for name in ("bib.json", "identity.json"):  # the trashed copy carries the key the other paper now has
        path = L.root / "trash" / a["id"] / name
        data = json.loads(path.read_text(encoding="utf-8"))
        path.chmod(0o600)
        data["key"] = key + "b"
        if "raw" in data:
            data["raw"] = data["raw"].replace(f"{key},", f"{key}b,")
        atomic_write_json(path, data)
    return a["id"]


def test_restore_reports_a_changed_citation_key(tc):
    L = _lib()
    a, c = _trash_with_taken_key(L, "alpha"), _trash_with_taken_key(L, "beta")
    res = _batch(tc, "restore", [a, c])
    assert res["ok"] == [a, c]
    assert [(r["id"], r["from"]) for r in res["renamed"]] == [(a, "alphab"), (c, "betab")]
    for r in res["renamed"]:
        assert r["to"] == L.get(r["id"])["bib"]["key"] != r["from"]


def test_single_restore_reports_a_changed_citation_key(tc):
    L = _lib()
    a = _trash_with_taken_key(L, "alpha")
    r = tc.post(f"/api/trash/{a}/restore")
    assert r.status_code == 200 and r.json()["key_renamed"] == {"from": "alphab", "to": L.get(a)["bib"]["key"]}

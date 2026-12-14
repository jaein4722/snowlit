"""bib.json version 3 / library format 3: the migration from a 0.2 (format 2) library, and the read-only guard
for a library or a bib.json written by a newer Snowlit (another device on the same synced folder)."""
import json
import os
import shutil
import stat

import pytest

from snowlit.bib import bib_store
from snowlit.storage import BIB_VERSION, FORMAT, Library, atomic_write_json
from tests.test_core import DBLP_SAM

HIT = {"key": "conf/iccv/KirillovMRMRGXW23", "title": "Segment Anything", "venue": "ICCV", "year": "2023",
       "type": "inproceedings"}


def _write_ro(path, data):
    if path.exists():  # Windows cannot replace a read-only destination during simulated sync.
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    atomic_write_json(path, data)
    os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # as 0.2 left them


def v2_library(root, n=3):
    """A library as Snowlit 0.2.1 leaves it: format 2, bib.json / identity.json version 2, the dblp upgrade
    check in meta.json."""
    (root / "papers").mkdir(parents=True)
    atomic_write_json(root / "library.json", {"format": 2})
    atomic_write_json(root / "folders.json", {"folders": []})
    states = [{"upgrade": HIT, "upgrade_error": None, "upgrade_checked_at": 100.0},
              {"upgrade": None, "upgrade_error": {"k": "source.badStatus", "v": {"source": "dblp", "status": 202}},
               "upgrade_checked_at": 200.0},
              {"candidate": None}]
    for i in range(n):
        d = root / "papers" / f"p_00000000000{i}"
        d.mkdir()
        atomic_write_json(d / "meta.json", {
            "id": d.name, "title": f"Paper {i}", "authors": ["A"], "year": "2023", "folders": [], "tags": [],
            "added_at": i, "has_pdf": False, "bib": {"checked_at": 5, "lookup_error": None, **states[i % 3]}})
        _write_ro(d / "bib.json", {
            "_notice": "x", "version": 2, "raw": DBLP_SAM.replace("kirillov2023segment", f"key{i}"),
            "status": "dblp", "source_url": "u", "is_preprint": i % 3 != 2, "key": f"key{i}",
            "record": {"type": "misc", "title": f"Paper {i}"}, "generated": True, "history": [], "key_history": [],
            "render_warnings": [], "overrides": {}, "versions": [], "x_future_field": i})
        _write_ro(d / "identity.json", {"_notice": "x", "version": 2, "arxiv_id": f"2304.0264{i}", "doi": "",
                                        "dblp_key": "", "key": f"key{i}"})
    return root


def snapshot(root):
    out = {}
    for d in sorted((root / "papers").iterdir()):
        out[d.name] = {n: json.loads((d / n).read_text(encoding="utf-8")) for n in ("bib.json", "identity.json",
                                                                                        "meta.json")}
        out[d.name]["meta.json"].pop("updated_at", None)
    return out


def test_v2_library_migrates_to_v3_keeping_every_field(tmp_path):
    root = v2_library(tmp_path / "lib")
    before = snapshot(root)
    L = Library(root)
    assert L.format == 2 and not L.read_only
    assert bib_store.migrate(L) == 3
    assert L.format == FORMAT == 3 and json.loads((root / "library.json").read_text(encoding="utf-8"))["format"] == 3
    after = snapshot(root)
    for pid, files in before.items():
        bib, ident = after[pid]["bib.json"], after[pid]["identity.json"]
        assert bib["version"] == ident["version"] == 3
        for k, v in files["bib.json"].items():  # every field kept, an unknown one too
            if k not in ("version", "_notice"):
                assert bib[k] == v
        assert {k: v for k, v in ident.items() if k not in ("version", "_notice")} == \
            {k: v for k, v in files["identity.json"].items() if k not in ("version", "_notice")}
        assert not set(after[pid]["meta.json"]["bib"]) & set(bib_store.LEGACY_UPGRADE)
        assert after[pid]["meta.json"]["bib"]["checked_at"] == 5  # other lookup state stays in meta.json
    p0, p1, p2 = (after[f"p_00000000000{i}"]["bib.json"]["published"] for i in range(3))
    assert p0["status"] == "confirmed" and p0["target"]["dblp_key"] == HIT["key"] and p0["checked_at"] == 100.0
    assert p0["sources"][0]["source"] == "dblp" and p0["sources"][0]["at"] == 100.0
    assert p1["status"] == "failed" and p1["sources"][0]["lookup_error"]["k"] == "source.badStatus"
    assert p2 is None  # a published entry: no question to answer
    # backups of every touched file, as they were
    backups = list((root / "backups").glob("bib-v3-*/papers/p_000000000000"))
    assert len(backups) == 1
    assert json.loads((backups[0] / "bib.json").read_text(encoding="utf-8"))["version"] == 2
    assert json.loads((backups[0] / "meta.json").read_text(encoding="utf-8"))["bib"]["upgrade"] == HIT
    m = Library(root).get("p_000000000000")
    assert m["bib"]["key"] == "key0" and m["arxiv_id"] == "2304.02640" and m["bib"]["published"]["status"] == "confirmed"
    assert bib_store.migrate(L) == 0  # idempotent


def test_interrupted_v3_migration_resumes_to_the_same_result(tmp_path, monkeypatch):
    clean = v2_library(tmp_path / "b")
    bib_store.migrate(Library(clean))
    root = v2_library(tmp_path / "a")
    L = Library(root)
    real, calls = bib_store.atomic_write_json, []

    def crash_on_second_meta(path, data, **kw):
        if path.name == "meta.json":
            calls.append(path)
            if len(calls) == 2:
                raise OSError("power cut")  # the second paper's bib.json is v3, its meta.json not yet cleaned
        return real(path, data, **kw)

    monkeypatch.setattr(bib_store, "atomic_write_json", crash_on_second_meta)
    with pytest.raises(OSError):
        bib_store.migrate(L)
    monkeypatch.setattr(bib_store, "atomic_write_json", real)
    assert L.format == 2 and json.loads((root / "library.json").read_text(encoding="utf-8"))["format"] == 2  # not marked done
    half = Library(root).get("p_000000000001")  # readable in between, nothing lost
    assert half["bib"]["published"]["status"] == "failed" and half["bib"]["key"] == "key1"
    bib_store.migrate(Library(root))
    assert Library(root).format == 3

    def strip(s):
        for files in s.values():
            for f in files.values():
                f.pop("_notice", None)
        return s
    assert strip(snapshot(root)) == strip(snapshot(clean))


def test_format_1_library_goes_straight_to_3(tmp_path):
    d = tmp_path / "papers" / "p_000000000abc"
    d.mkdir(parents=True)
    atomic_write_json(d / "meta.json", {
        "id": d.name, "title": "Segment Anything", "authors": ["A"], "year": "2023", "arxiv_id": "2304.02643",
        "doi": "", "folders": [], "tags": [], "added_at": 1, "has_pdf": False,
        "bib": {"raw": DBLP_SAM, "status": "dblp", "key": "kirillov2023segment", "source_url": "u",
                "is_preprint": True, "checked_at": 5, "upgrade": HIT, "upgrade_checked_at": 7.0}})
    L = Library(tmp_path)
    assert bib_store.migrate(L) == 2  # one paper, two steps
    m = Library(tmp_path).get("p_000000000abc")
    assert L.format == 3 and m["bib"]["key"] == "kirillov2023segment" and m["arxiv_id"] == "2304.02643"
    assert m["bib"]["published"]["target"]["dblp_key"] == HIT["key"] and "upgrade" not in m["bib"]


def test_a_v2_file_in_a_v3_library_is_read_and_upgraded_on_write(tmp_path):
    root = v2_library(tmp_path / "lib", 1)
    atomic_write_json(root / "library.json", {"format": 3})  # e.g. restored from an old backup
    L = Library(root)
    assert not L.read_only and L.get("p_000000000000")["bib"]["key"] == "key0"
    bib_store.rename_key(L, "p_000000000000", "renamed")
    assert json.loads((root / "papers" / "p_000000000000" / "bib.json").read_text(encoding="utf-8"))["version"] == 3


# ---------------- the read-only guard ----------------
def newer_bib(L, pid):
    path = L.pdir(pid) / "bib.json"
    data = json.loads(path.read_text(encoding="utf-8")) | {"version": BIB_VERSION + 1, "x_next": {"keep": "me"}}
    _write_ro(path, data)
    return path, path.read_bytes()


def test_a_newer_bib_json_makes_the_library_read_only(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    other = L.create_paper({"title": "y"}, None)["id"]
    L2 = Library(tmp_path)
    assert not L2.read_only
    path, raw = newer_bib(L, pid)  # synced in while Snowlit runs: seen when the paper is read
    assert {p["id"] for p in L2.papers()} == {pid, other}  # still readable
    assert L2.read_only and pid in str(L2.read_only_reason)
    assert Library(tmp_path).read_only  # and at the next opening, before anything is read
    for write in (lambda: L2.save_meta(L2.get(other)), lambda: bib_store.rename_key(L2, pid, "k"),
                  lambda: L2.create_folder("f"), lambda: L2.write_blob(other, "annotations", {})):
        with pytest.raises(ValueError):
            write()
    assert path.read_bytes() == raw


def test_writing_over_a_newer_file_is_refused_even_unseen(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    meta = L.get(pid)
    path, raw = newer_bib(L, pid)  # synced in after Snowlit read the paper
    with pytest.raises(ValueError):
        bib_store.set_identifiers(L, meta, source="user", doi="10.1/x")
    assert path.read_bytes() == raw and L.read_only


def test_a_newer_marker_arriving_by_sync_stops_writes(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    atomic_write_json(tmp_path / "library.json", {"format": FORMAT + 1})
    with pytest.raises(ValueError):
        L.save_meta(L.get(pid))
    assert L.read_only and str(FORMAT + 1) in str(L.read_only_reason)


def test_derived_caches_are_skipped_not_errors_when_read_only(tmp_path):
    from snowlit import service
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    atomic_write_json(tmp_path / "library.json", {"format": FORMAT + 1})
    L2 = Library(tmp_path)
    assert service.references(L2, pid)["entries"] == []  # no PDF: nothing to read, and nothing stored
    assert not (L2.pdir(pid) / "references.json").exists()


def test_the_server_opens_a_newer_library_read_only_and_says_why(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from snowlit import server
    lib_dir = tmp_path / "lib"
    L = Library(lib_dir)
    pid = L.create_paper({"title": "x"}, None)["id"]
    path, raw = newer_bib(L, pid)
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(lib_dir))
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    h = tc.get("/api/health", headers={"X-Snowlit-Lang": "en"}).json()
    assert h["read_only"] and "newer Snowlit" in h["read_only_reason"]
    assert tc.get(f"/api/papers/{pid}").status_code == 200  # reading works
    for r in (tc.patch(f"/api/papers/{pid}", json={"title": "y"}, headers={"X-Snowlit-Lang": "en"}),
              tc.put(f"/api/papers/{pid}/annotations", json={"items": []}, headers={"X-Snowlit-Lang": "en"}),
              tc.post("/api/folders", json={"name": "f"}, headers={"X-Snowlit-Lang": "en"})):
        assert r.status_code == 409 and "newer Snowlit" in r.json()["detail"]
    assert path.read_bytes() == raw  # startup (migration, re-render) changed nothing
    server._state.clear()


def test_the_server_migrates_a_v2_library_at_startup(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from snowlit import server
    root = v2_library(tmp_path / "lib")
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(root))
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    assert not tc.get("/api/health").json()["read_only"]
    assert json.loads((root / "library.json").read_text(encoding="utf-8"))["format"] == 3
    papers = {p["id"]: p for p in tc.get("/api/papers").json()}
    assert papers["p_000000000000"]["has_upgrade"] and not papers["p_000000000001"]["has_upgrade"]
    server._state.clear()


def test_trashed_papers_are_migrated_too(tmp_path):
    root = v2_library(tmp_path / "lib", 2)
    (root / "trash").mkdir()
    os.replace(root / "papers" / "p_000000000001", root / "trash" / "p_000000000001")
    L = Library(root)
    assert bib_store.migrate(L) == 2
    t = root / "trash" / "p_000000000001"
    bib = json.loads((t / "bib.json").read_text(encoding="utf-8"))
    assert bib["version"] == 3 and bib["published"]["status"] == "failed" and bib["x_future_field"] == 1
    assert "upgrade_error" not in json.loads((t / "meta.json").read_text(encoding="utf-8"))["bib"]
    assert json.loads((root / "backups" / next((root / "backups").iterdir()).name / "trash" / "p_000000000001" /
                       "bib.json").read_text(encoding="utf-8"))["version"] == 2
    restored = L.restore_paper("p_000000000001")
    assert restored["bib"]["published"]["status"] == "failed" and restored["bib"]["key"] == "key1"


def test_ai_features_that_keep_their_answer_do_not_call_the_model_when_read_only(tmp_path, monkeypatch):
    import asyncio

    from snowlit.ai import features
    from snowlit.storage import LibraryReadOnly
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    cid = features.new_chat(L, pid)["id"]
    atomic_write_json(tmp_path / "library.json", {"format": FORMAT + 1})
    called = []
    monkeypatch.setattr(features, "get_provider", lambda cfg, name: called.append(name))
    cfg = {"features": {}, "jev": {"enabled": True, "route_chat": True}, "ui_language": "en"}
    for go in (lambda: features.summary3(L, cfg, pid, force=True), lambda: features.highlights(L, cfg, pid, force=True),
               lambda: features.chat(L, cfg, pid, cid, "what is new here?")):
        with pytest.raises(LibraryReadOnly):
            asyncio.run(go())

    async def stream():
        return [ev async for ev in features.stream_job(cfg, features.job_translate_note(L, cfg, pid, "hello", 1))]
    with pytest.raises(LibraryReadOnly):
        asyncio.run(stream())
    assert called == []


def test_a_read_never_fails_because_its_cache_cannot_be_written(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    assert not L.read_only
    atomic_write_json(tmp_path / "library.json", {"format": FORMAT + 1})  # synced in mid-session
    from snowlit import service
    assert service.references(L, pid)["entries"] == []  # served; its cache skipped, not LibraryReadOnly
    assert not (L.pdir(pid) / "references.json").exists() and L.read_only


# ---- every file of a paper is looked at before any is written ----

def test_a_newer_identity_json_stops_the_write_before_bib_json_is_replaced(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    meta = L.get(pid)
    ident = L.pdir(pid) / "identity.json"
    _write_ro(ident, json.loads(ident.read_text(encoding="utf-8")) | {"version": BIB_VERSION + 1})  # synced first
    bib = L.pdir(pid) / "bib.json"
    before = (bib.stat().st_ino, bib.stat().st_mtime_ns)
    with pytest.raises(ValueError):
        bib_store.set_identifiers(L, meta, source="user", doi="10.1/x")
    assert (bib.stat().st_ino, bib.stat().st_mtime_ns) == before and L.read_only  # not even rewritten


@pytest.mark.parametrize("version", [BIB_VERSION + 1, "4-beta"])
def test_a_newer_trashed_paper_keeps_the_library_read_only_and_unmarked(tmp_path, version):
    root = v2_library(tmp_path / "lib", 2)
    (root / "trash").mkdir()
    t = root / "trash" / "p_000000000001"
    os.replace(root / "papers" / "p_000000000001", t)
    _write_ro(t / "bib.json", json.loads((t / "bib.json").read_text(encoding="utf-8")) | {"version": version})
    raw = (t / "bib.json").read_bytes()
    L = Library(root)
    bib_store.migrate(L)  # no TypeError on a version that isn't a number: it is newer
    assert L.read_only and L.format == 2
    assert json.loads((root / "library.json").read_text(encoding="utf-8"))["format"] == 2
    assert (t / "bib.json").read_bytes() == raw


def test_a_paper_without_bib_files_is_reported_and_its_0_2_answer_still_read(tmp_path):
    root = v2_library(tmp_path / "lib", 1)  # one preprint whose 0.2 check found a published version
    d = root / "papers" / "p_000000000000"
    for name in ("bib.json", "identity.json"):  # not synced yet
        os.chmod(d / name, stat.S_IRUSR | stat.S_IWUSR)
        os.remove(d / name)
    L = Library(root)
    bib_store.migrate(L)
    assert L.unmigrated == ["p_000000000000"] and not L.read_only
    assert L.format == 2  # not marked: the next start tries again
    assert L.get("p_000000000000")["title"] == "Paper 0"  # still readable


def test_a_0_2_answer_not_yet_migrated_is_read_in_the_current_shape(tmp_path):
    root = v2_library(tmp_path / "lib", 1)  # one preprint whose 0.2 check found a published version
    from snowlit.server import _has_upgrade
    b = Library(root).get("p_000000000000")["bib"]  # before (or without) the migration
    assert b["published"]["status"] == "confirmed" and b["published"]["target"]["dblp_key"] == HIT["key"]
    assert _has_upgrade(b)


def test_the_v3_migration_leaves_sync_conflict_copies_alone(tmp_path):
    root = v2_library(tmp_path / "lib", 1)
    copy = root / "papers" / "p_000000000000 (conflicted copy)"
    shutil.copytree(root / "papers" / "p_000000000000", copy)
    other = root / "papers" / "p_0000000000ff"  # a folder whose meta.json names another paper
    shutil.copytree(root / "papers" / "p_000000000000", other)
    before = {d: (d / "bib.json").read_bytes() for d in (copy, other)}
    L = Library(root)
    bib_store.migrate(L)
    assert L.format == 3 and json.loads((root / "papers" / "p_000000000000" / "bib.json").read_text(encoding="utf-8"))["version"] == 3
    assert {d: (d / "bib.json").read_bytes() for d in (copy, other)} == before


def test_a_file_turning_newer_during_the_migration_stops_it_before_that_paper_is_written(tmp_path, monkeypatch):
    root = v2_library(tmp_path / "lib", 2)
    second = root / "papers" / "p_000000000001"
    raw = (second / "bib.json").read_bytes()
    real = bib_store._backup

    def sync_arrives(lib, step, stamp, d, names):  # while the first paper is migrated
        if d.name == "p_000000000000":
            _write_ro(second / "identity.json", json.loads((second / "identity.json").read_text(encoding="utf-8")) |
                      {"version": BIB_VERSION + 1})
        return real(lib, step, stamp, d, names)
    monkeypatch.setattr(bib_store, "_backup", sync_arrives)
    L = Library(root)
    with pytest.raises(ValueError):
        bib_store.migrate(L)
    assert (second / "bib.json").read_bytes() == raw and L.read_only
    assert json.loads((root / "library.json").read_text(encoding="utf-8"))["format"] == 2


def test_a_newer_file_synced_in_after_its_backup_is_not_overwritten(tmp_path, monkeypatch):
    """The writer checks the file it replaces, not only the preflight: a newer identity.json that arrives between
    the paper's backup and its write is kept (the backup holds only the old one), and the library stays unmarked."""
    root = v2_library(tmp_path / "lib", 1)
    d = root / "papers" / "p_000000000000"
    newer = {"version": BIB_VERSION + 1, "arxiv_id": "2304.02640", "x_newer": "keep"}
    real = bib_store._backup

    def sync_arrives(lib, step, stamp, directory, names):
        real(lib, step, stamp, directory, names)
        _write_ro(d / "identity.json", newer)
    monkeypatch.setattr(bib_store, "_backup", sync_arrives)
    L = Library(root)
    with pytest.raises(ValueError):
        bib_store.migrate(L)
    assert json.loads((d / "identity.json").read_text(encoding="utf-8")) == newer and L.read_only
    assert json.loads((root / "library.json").read_text(encoding="utf-8"))["format"] == 2


def test_a_paper_whose_meta_json_is_still_arriving_keeps_the_library_unmarked(tmp_path):
    """meta.json that can't be parsed yet (a sync not finished) is an incomplete paper: the format is not marked,
    so its legacy entry is migrated once the file is complete."""
    from tests.test_bib_store import _old_library
    _old_library(tmp_path, 2)
    d = tmp_path / "papers" / "p_000000000001"
    saved = (d / "meta.json").read_bytes()
    (d / "meta.json").write_text("{", encoding="utf-8")
    L = Library(tmp_path)
    bib_store.migrate(L)
    assert L.unmigrated == [d.name] and L.format < FORMAT
    (d / "meta.json").write_bytes(saved)
    L = Library(tmp_path)
    bib_store.migrate(L)
    assert L.format == FORMAT and not L.read_only
    assert L.get(d.name)["bib"]["raw"] == json.loads(saved)["bib"]["raw"]


def test_a_paper_without_bib_files_takes_no_writes_until_they_arrive(tmp_path):
    """Nothing writes empty companions in place of the ones still syncing; the other papers stay writable."""
    from snowlit.storage import LibraryReadOnly
    root = v2_library(tmp_path / "lib", 2)
    d = root / "papers" / "p_000000000000"
    for name in ("bib.json", "identity.json"):
        os.chmod(d / name, stat.S_IRUSR | stat.S_IWUSR)
        os.remove(d / name)
    L = Library(root)
    bib_store.migrate(L)
    with pytest.raises(LibraryReadOnly):
        bib_store.set_identifiers(L, L.get(d.name), source="user", title="Edited")
    with pytest.raises(LibraryReadOnly):
        L.save_meta(L.get(d.name) | {"tags": ["x"]})
    assert not (d / "bib.json").exists() and not (d / "identity.json").exists()
    assert not L.read_only and not L.can_cache(d.name)
    other = bib_store.set_identifiers(L, L.get("p_000000000001"), source="user", title="Edited")
    assert other["id_title"] == "Edited"


def test_fields_snowlit_does_not_know_survive_startup_and_later_writes(tmp_path, monkeypatch):
    """The migration keeps unknown fields; the startup re-render and every later write keep them too."""
    from fastapi.testclient import TestClient

    from snowlit import server
    root = v2_library(tmp_path / "lib", 1)
    d = root / "papers" / "p_000000000000"
    ident = json.loads((d / "identity.json").read_text(encoding="utf-8"))
    _write_ro(d / "identity.json", ident | {"x_id_field": "keep"})
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(root))
    server._state.clear()
    try:
        TestClient(server.app, base_url="http://localhost").get("/api/health")
        L = server.lib()
        assert json.loads((d / "bib.json").read_text(encoding="utf-8"))["x_future_field"] == 0
        bib_store.set_identifiers(L, L.get(d.name), source="user", title="Edited")
        bib_store.rename_key(L, d.name, "renamed2023")
    finally:
        server._state.clear()
    bib = json.loads((d / "bib.json").read_text(encoding="utf-8"))
    ident = json.loads((d / "identity.json").read_text(encoding="utf-8"))
    assert bib["x_future_field"] == 0 and bib["key"] == "renamed2023"
    assert ident["x_id_field"] == "keep" and ident["title"] == "Edited" and ident["version"] == BIB_VERSION

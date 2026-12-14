import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError

import pytest

from snowlit import server
from snowlit.bib import bib_store
from snowlit.storage import FORMAT, Library, atomic_write_json
from tests.test_bib_store import _old_library


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "library"))
    monkeypatch.setattr(server, "_state", {})
    return tmp_path / "library"


@pytest.mark.parametrize("marker", ["{", "null", "[]", '{"format": "2"}', "{}"])
def test_unreadable_library_marker_stays_untouched(root, marker):
    root.mkdir()
    (root / "library.json").write_text(marker, encoding="utf-8")
    lib = server.lib()
    assert lib.read_only
    with pytest.raises(ValueError, match=".+"):
        lib.create_paper({}, None)
    assert list(root.iterdir()) == [root / "library.json"]


@pytest.mark.parametrize("version", [99, "3", None, True])
def test_scan_includes_expired_trash_before_migration(root, version):
    lib = Library(root)
    pid = lib.create_paper({}, None)["id"]
    lib.delete_paper(pid)
    d = root / "trash" / pid
    atomic_write_json(d / "trashed.json", {"at": 0})
    path = d / "identity.json"
    path.chmod(0o600)
    atomic_write_json(path, {"version": version})
    opened = server.lib()
    assert opened.read_only and path.exists() and not (root / "library.json").exists()
    for action in (lambda: opened.delete_paper(pid), lambda: opened.restore_paper(pid), opened.purge_trash):
        with pytest.raises(ValueError):
            action()
    assert path.exists()


@pytest.mark.parametrize("operation", ["rename", "attach", "blob", "trash"])
def test_late_newer_companion_prevents_every_write(root, operation):
    lib = server.lib()
    m = lib.create_paper({}, b"%PDF-original")
    pid = m["id"]
    bib_store.apply_paste(lib, {}, m, bib_store.UserPaste("@misc{k,title={A}}"))
    d = lib.pdir(pid)
    path = d / "identity.json"
    path.chmod(0o600)
    atomic_write_json(path, {"version": 99})
    before = {p.name: p.read_bytes() for p in d.iterdir()}
    actions = {"rename": lambda: bib_store.rename_key(lib, pid, "new"),
               "attach": lambda: lib.attach_pdf(pid, b"%PDF-new"),
               "blob": lambda: lib.write_blob(pid, "text", {}),
               "trash": lambda: lib.delete_paper(pid)}
    with pytest.raises(ValueError):
        actions[operation]()
    assert {p.name: p.read_bytes() for p in d.iterdir()} == before


def test_missing_companion_is_reported(root):
    lib = Library(root)
    pid = lib.create_paper({}, None)["id"]
    lib.set_format(2)
    path = lib.pdir(pid) / "identity.json"
    path.chmod(0o600)
    path.unlink()
    opened = server.lib()
    assert opened.read_only
    with pytest.raises(ValueError, match="identity.json"):
        opened.create_paper({}, None)


def test_missing_meta_is_reported_before_migration(root):
    lib = Library(root)
    pid = lib.create_paper({}, None)["id"]
    (lib.pdir(pid) / "meta.json").unlink()
    opened = server.lib()
    with pytest.raises(ValueError, match="meta.json"):
        opened.create_folder("Reading")
    assert not (root / "library.json").exists()


def test_incomplete_sync_recovers_on_next_request(root):
    lib = Library(root)
    pid = lib.create_paper({}, None)["id"]
    lib.set_format(2)
    path = lib.pdir(pid) / "identity.json"
    data = path.read_bytes()
    path.chmod(0o600)
    path.unlink()
    assert server.lib().read_only
    path.write_bytes(data)
    assert not server.lib().read_only


def test_migration_preflights_changes_since_open(root):
    _old_library(root, 2)
    lib = Library(root)
    last = root / "papers" / "p_000000000001"
    atomic_write_json(last / "identity.json", {"version": 50})
    with pytest.raises(ValueError):
        bib_store.migrate(lib)
    assert not (root / "backups").exists()
    assert not (root / "papers" / "p_000000000000" / "bib.json").exists()


def test_migration_ignores_conflicting_directories(root):
    _old_library(root, 1)
    good = root / "papers" / "p_000000000000"
    for name in ("p_000000000001", good.name + " (conflicted copy)"):
        other = good.with_name(name)
        shutil.copytree(good, other)
        meta = json.loads((other / "meta.json").read_text(encoding="utf-8"))
        meta["title"] = "conflict"
        atomic_write_json(other / "meta.json", meta)
    lib = server.lib()
    assert [m["title"] for m in lib.papers()] == ["Paper 0"]
    assert not (good.with_name("p_000000000001") / "bib.json").exists()


def test_migration_failure_blocks_writes_then_retries(root, monkeypatch):
    _old_library(root, 1)
    migrate = bib_store.migrate
    def fail(lib):
        raise OSError("unavailable disk")
    monkeypatch.setattr(bib_store, "migrate", fail)
    failed = server.lib()
    assert failed.read_only
    with pytest.raises(ValueError, match="unavailable disk"):
        failed.create_folder("Reading")
    monkeypatch.setattr(bib_store, "migrate", migrate)
    recovered = server.lib()
    assert recovered.format == FORMAT and not recovered.read_only and recovered is server.lib()
    assert failed.read_only


def test_first_request_waits_for_migration(root, monkeypatch):
    entered, release, second = (threading.Event() for _ in range(3))
    migrate = bib_store.migrate
    def slow(lib):
        entered.set()
        assert release.wait(5)
        return migrate(lib)
    def open_again():
        second.set()
        return server.lib().format
    monkeypatch.setattr(bib_store, "migrate", slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(server.lib)
        assert entered.wait(5)
        next_request = pool.submit(open_again)
        assert second.wait(5)
        try:
            with pytest.raises(TimeoutError):
                next_request.result(0.1)
        finally:
            release.set()
        assert first.result().format == next_request.result() == FORMAT


def test_folder_delete_preflights_all_affected_papers(root):
    lib = server.lib()
    parent = lib.create_folder("Parent")["id"]
    child = lib.create_folder("Child", parent)["id"]
    papers = [lib.create_paper({"folders": [fid]}, None)["id"] for fid in (parent, child)]
    companion = lib.pdir(papers[1]) / "identity.json"
    companion.chmod(0o600)
    atomic_write_json(companion, {"version": 99})
    paths = [root / "folders.json", *(lib.pdir(pid) / "meta.json" for pid in papers)]
    before = [p.read_bytes() for p in paths]
    with pytest.raises(ValueError):
        lib.delete_folder(parent)
    assert [p.read_bytes() for p in paths] == before


def test_interrupted_creation_is_invisible_and_retryable(root, monkeypatch):
    lib = server.lib()
    def interrupted(*args):
        # Even a separate opener while the final write is failing sees a healthy library.
        assert not Library(root).read_only
        raise OSError("full disk")

    with monkeypatch.context() as m:
        m.setattr(lib, "_save_meta_at", interrupted)
        with pytest.raises(OSError, match="full disk"):
            lib.create_paper({"title": "New"}, b"%PDF-fixture")
    reopened = Library(root)
    assert not reopened.read_only and reopened.papers() == []
    created = reopened.create_paper({"title": "New"}, b"%PDF-fixture")
    assert [p["id"] for p in reopened.papers()] == [created["id"]]


def test_cached_library_recovers_after_late_companion_arrives(root):
    lib = server.lib()
    pid = lib.create_paper({}, None)["id"]
    path = lib.pdir(pid) / "identity.json"
    old = path.read_bytes()
    path.chmod(0o600)
    path.unlink()
    with pytest.raises(ValueError, match="identity.json"):
        lib.save_meta(lib.get(pid))
    assert server.lib().read_only
    path.write_bytes(old)
    restored = server.lib()
    assert not restored.read_only
    assert restored.create_folder("Recovered")["name"] == "Recovered"

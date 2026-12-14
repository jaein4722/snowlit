import os
import stat

import pytest
from fastapi.testclient import TestClient

from snowlit import server
from snowlit.bib import bib_store
from snowlit.storage import atomic_write_json
from tests.test_bib_store import resolved
from tests.test_core import make_pdf


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setattr(server, "_state", {})
    return TestClient(server.app, base_url="http://localhost")


def test_read_only_reads_and_settings_never_change_library(client):
    lib = server.lib()
    p = lib.create_paper({}, make_pdf())
    bib_store.apply_resolved(lib, {}, p, resolved())
    atomic_write_json(lib.root / "library.json", {"format": 99})
    server._state.clear()
    def snapshot():
        return {f: (f.stat().st_mtime_ns, f.read_bytes()) for f in lib.root.rglob("*") if f.is_file()}
    before = snapshot()
    for route in ("references", "equations", "text", "translated.pdf"):
        result = client.get(f"/api/papers/{p['id']}/{route}")
        assert result.status_code == 200, (route, result.text[:100])
        if route == "translated.pdf":
            assert result.content.startswith(b"%PDF")
    assert client.put("/api/settings", json={"bib_preset": "compact"}).status_code == 200
    assert client.get("/api/settings").json()["bib_preset"] == "compact"
    assert snapshot() == before


def test_readonly_file_setting_applies_immediately(client):
    lib = server.lib()
    pid = lib.create_paper({}, None)["id"]
    for enabled in (False, True):
        assert client.put("/api/settings", json={"bib_readonly_files": enabled}).status_code == 200
        for d in (lib.pdir(pid), lib.pdir(lib.create_paper({}, None)["id"])):
            for name in ("bib.json", "identity.json"):
                assert bool((d / name).stat().st_mode & stat.S_IWUSR) != enabled


def test_rerender_only_replaces_changed_text(client, monkeypatch):
    lib = server.lib()
    p = lib.create_paper({}, None)
    bib_store.apply_resolved(lib, {}, p, resolved())
    path = lib.pdir(p["id"]) / "bib.json"
    from snowlit.storage import read_json
    core = read_json(path)
    core.pop("render_warnings", None)
    path.chmod(0o600)
    atomic_write_json(path, core)
    replaced = []
    replace = os.replace
    def track(src, dst):
        replaced.append(dst.name)
        return replace(src, dst)
    monkeypatch.setattr(os, "replace", track)
    assert bib_store.rerender_all(lib, {}) == 0
    assert replaced == []
    assert bib_store.rerender_all(lib, {"bib_preset": "custom", "bib_fields": []}) == 1
    assert replaced == ["bib.json"]


@pytest.mark.parametrize(("route", "writer"), [
    ("references", "write_blob"), ("equations", "write_blob"), ("text", "write_blob"),
    ("translated.pdf", "write_bytes"), ("translated.pdf", "write_blob"),
])
def test_cache_write_failure_still_serves_result(client, monkeypatch, route, writer):
    lib = server.lib()
    pid = lib.create_paper({}, make_pdf())["id"]
    attempts = []
    def denied(*args):
        attempts.append(args)
        raise PermissionError("cache is read-only")
    monkeypatch.setattr(lib, writer, denied)
    result = client.get(f"/api/papers/{pid}/{route}")
    assert attempts
    assert result.status_code == 200
    if route == "translated.pdf":
        assert result.content.startswith(b"%PDF")
    elif route == "text":
        assert result.json()["pages"]
    else:
        assert "version" in result.json()

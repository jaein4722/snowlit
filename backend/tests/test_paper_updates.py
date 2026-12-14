import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from snowlit import config, service
from snowlit.ai import features
from snowlit.bib import bib_store
from snowlit.storage import Library, atomic_write_json
from tests.test_bib_store import resolved
from tests.test_equation import png


def paste(lib, p, key):
    return bib_store.apply_paste(lib, {}, p, bib_store.UserPaste(f"@misc{{{key}, title={{A}}}}", True))


def test_key_reserved_in_trash_and_old_collision_reported(tmp_path):
    lib = Library(tmp_path)
    a, b = (lib.create_paper({}, None) for _ in range(2))
    paste(lib, a, "alpha")
    lib.delete_paper(a["id"])
    assert paste(lib, b, "alpha")["bib"]["key"] == "alphab"
    # Same key in an older library, produced before the trash reserved keys.
    for name in ("bib.json", "identity.json"):
        path = tmp_path / "trash" / a["id"] / name
        data = json.loads(path.read_text(encoding="utf-8"))
        path.chmod(0o600)
        data["key"] = "alphab"
        if "raw" in data:
            data["raw"] = data["raw"].replace("alpha,", "alphab,")
        atomic_write_json(path, data)
    back = lib.restore_paper(a["id"])
    assert back["key_renamed"]["from"] == "alphab"
    assert back["bib"]["key_history"][-1]["to"] == back["bib"]["key"] != "alphab"


@pytest.mark.parametrize("remove", [False, True])
def test_resolve_merges_into_current_paper(tmp_path, monkeypatch, remove):
    lib = Library(tmp_path)
    p = lib.create_paper({}, None)
    paste(lib, p, "original")
    pid = p["id"]
    class Resolver:
        notes = candidate = None
        async def resolve(self, **kw):
            if remove:
                lib.delete_paper(pid)
            else:
                m = lib.get(pid)
                m["tags"] = ["reading"]
                lib.save_meta(m)
                bib_store.rename_key(lib, pid, "pinned")
            return resolved()
    monkeypatch.setattr(service, "make_resolver", lambda *args: Resolver())
    if remove:
        with pytest.raises(KeyError):
            asyncio.run(service.resolve_bib(lib, {}, pid, object()))
        assert not lib.pdir(pid).exists()
    else:
        result = asyncio.run(service.resolve_bib(lib, {}, pid, object()))
        assert result["tags"] == ["reading"] and result["bib"]["key"] == "pinned"


def test_equation_result_keeps_concurrent_edit(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    pid = lib.create_paper({}, None)["id"]
    async def fake_run(*args):
        features.save_equation(lib, pid, 2, [0, 0, 1, 1], "y")
        return {"text": "x"}
    monkeypatch.setattr(features, "run_job", fake_run)
    asyncio.run(features.equation(lib, config.DEFAULT, pid, png(), 1, [0, 0, 1, 1]))
    assert {x["latex"] for x in lib.read_blob(pid, "ai/equations")["items"]} == {"x", "y"}


def test_manual_equation_edit_wins_over_in_flight_transcription(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    pid = lib.create_paper({}, None)["id"]
    rect = [0, 0, 1, 1]
    async def fake_run(*args):
        features.save_equation(lib, pid, 1, rect, "corrected")
        return {"text": "transcribed"}
    monkeypatch.setattr(features, "run_job", fake_run)
    result = asyncio.run(features.equation(lib, config.DEFAULT, pid, png(), 1, rect, force=True))
    assert result["latex"] == lib.read_blob(pid, "ai/equations")["items"][0]["latex"] == "corrected"


def test_chats_preserve_parallel_creations(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    pid = lib.create_paper({}, None)["id"]
    start = Barrier(4)
    read = features.list_chats
    def delayed(*args):
        result = read(*args)
        time.sleep(0.015)
        return result
    monkeypatch.setattr(features, "list_chats", delayed)
    def create(i):
        start.wait(timeout=5)
        features.new_chat(lib, pid, str(i))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(create, range(4)))
    assert {c["title"] for c in read(lib, pid)} == {"0", "1", "2", "3"}


def test_concurrent_papers_receive_distinct_keys(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    ps = [lib.create_paper({}, None) for _ in range(4)]
    start = Barrier(len(ps))
    original = bib_store.unique_key
    def slow(*args):
        key = original(*args)
        time.sleep(0.015)
        return key
    monkeypatch.setattr(bib_store, "unique_key", slow)
    def assign(p):
        start.wait(timeout=5)
        return paste(lib, p, "alpha")["bib"]["key"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        keys = list(pool.map(assign, ps))
    assert len(set(keys)) == len(ps)


def test_bibliographic_writer_preserves_changes_since_read(tmp_path):
    lib = Library(tmp_path)
    m = lib.create_paper({}, None)
    paste(lib, m, "original")
    before = lib.get(m["id"])
    bib_store.rename_key(lib, m["id"], "pinned")
    bib_store.set_identifiers(lib, before, source="user", doi="10.1000/example")
    assert lib.get(m["id"])["bib"]["key"] == "pinned"
    bib_store.apply_resolved(lib, {}, m, resolved())
    assert lib.get(m["id"])["bib"]["key"] == "pinned"

"""Bibliographic guardrails, Layer 1 (docs/BIB_GUARDRAILS.md 4.1–4.2): one writer, typed inputs, split files."""
import json
import os
import re
import stat
from pathlib import Path

import pytest

from snowlit.bib import bib_store
from snowlit.bib.resolver import Resolved
from snowlit.storage import Library, atomic_write_json
from tests.test_core import DBLP_SAM

PKG = Path(__file__).resolve().parents[1] / "snowlit"
CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True, "jev": {"enabled": False}}
REC = {"type": "inproceedings", "title": "Segment Anything", "authors": ["Alexander Kirillov", "Eric Mintun"],
       "booktitle": "ICCV", "year": "2023", "pages": "3992--4003", "dblp_key": "conf/iccv/KirillovMRMRGXW23"}


def resolved(rec=REC):
    return Resolved(dict(rec), "dblp", "https://dblp.org/rec/" + rec["dblp_key"])


def test_only_bib_store_writes_bibliographic_files():
    hits = []
    for path in PKG.rglob("*.py"):
        rel = path.relative_to(PKG).as_posix()
        text = path.read_text(encoding="utf-8")
        if rel == "bib/bib_store.py":
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if re.search(r'"(bib|identity)\.json"|BIB_FILE|ID_FILE', line):
                reading = re.search(r"read_json\(|\.stat\(|BIB_FILE, ID_FILE = |for name in \(BIB_FILE, ID_FILE\)", line)
                if not (rel == "storage.py" and reading):
                    hits.append(f"{rel}:{n}: {line.strip()}")
            if re.search(r'write_blob\([^)]*"(bib|identity|meta)"', line):
                hits.append(f"{rel}:{n}: {line.strip()}")
    assert not hits, "only bib/bib_store.py may write bibliographic files:\n" + "\n".join(hits)


def test_blob_api_cannot_reach_the_bib_files(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    for name in ("bib", "identity", "meta"):
        with pytest.raises(ValueError):
            L.write_blob(pid, name, {"raw": "@misc{evil, title={x}}"})


def test_save_meta_cannot_change_bibliographic_data(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "Segment Anything", "arxiv_id": "2304.02643"}, None)
    bib_store.apply_resolved(L, CFG, p, resolved())
    before = L.get(p["id"])
    m = L.get(p["id"])
    m["bib"]["raw"] = "@misc{hacked, title={Nope}}"
    m["bib"]["key"] = "hacked"
    m["arxiv_id"], m["doi"] = "9999.99999", "10.1/evil"
    L.save_meta(m)
    after = L.get(p["id"])
    assert after["bib"]["raw"] == before["bib"]["raw"] and after["bib"]["key"] == before["bib"]["key"]
    assert after["arxiv_id"] == "2304.02643" and after["doi"] == ""
    on_disk = json.loads((L.pdir(p["id"]) / "meta.json").read_text(encoding="utf-8"))
    assert "raw" not in on_disk["bib"] and "arxiv_id" not in on_disk  # meta.json holds no bib data


def test_meta_json_alone_is_never_trusted(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    path = L.pdir(pid) / "meta.json"
    m = json.loads(path.read_text(encoding="utf-8"))
    m["bib"] = {"raw": "@misc{evil, title={x}}", "status": "dblp", "key": "evil"}
    m["doi"] = "10.1/evil"
    atomic_write_json(path, m)  # someone edits meta.json by hand
    got = L.get(pid)
    assert got["bib"]["raw"] == "" and got["bib"]["status"] == "unresolved" and got["doi"] == ""


def test_typed_inputs_only():
    with pytest.raises(TypeError):
        bib_store.apply_resolved(None, CFG, {}, {"record": REC})  # a dict that looks like a result
    with pytest.raises(TypeError):
        bib_store.apply_paste(None, CFG, {}, "@misc{x, title={y}}")  # a bare string
    with pytest.raises(TypeError):
        bib_store.apply_import(None, CFG, {"id": "x"}, "@misc{x, title={y}}", None)  # a .bib entry as a bare string


def test_files_are_read_only_but_snowlit_can_still_replace_them(tmp_path):
    L = Library(tmp_path)
    p = L.create_paper({"title": "Segment Anything"}, None)
    bib_store.apply_resolved(L, CFG, p, resolved())
    path = L.pdir(p["id"]) / "bib.json"
    assert not os.stat(path).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    with pytest.raises(PermissionError):
        path.open("w", encoding="utf-8")  # an editor writing in place fails at once
    bib_store.rename_key(L, p["id"], "sam2023")
    bib_store.rename_key(L, p["id"], "sam2023b")
    assert L.get(p["id"])["bib"]["key"] == "sam2023b"


def test_migration_moves_bib_data_out_of_meta_once(tmp_path):
    L = Library(tmp_path)
    d = tmp_path / "papers" / "p_000000000abc"
    d.mkdir(parents=True)
    old = {"id": "p_000000000abc", "title": "Segment Anything", "authors": ["Alexander Kirillov"], "year": "2023",
           "arxiv_id": "2304.02643", "doi": "", "folders": [], "tags": [], "added_at": 1, "has_pdf": False,
           "bib": {"raw": DBLP_SAM, "status": "dblp", "key": "kirillov2023segment", "source_url": "u",
                   "is_preprint": False, "checked_at": 5, "candidate": None, "history": [], "lookup_error": None}}
    atomic_write_json(d / "meta.json", old)
    assert bib_store.migrate(L) == 1
    m = L.get("p_000000000abc")
    assert m["bib"]["raw"] == DBLP_SAM and m["bib"]["key"] == "kirillov2023segment" and m["arxiv_id"] == "2304.02643"
    assert m["bib"]["checked_at"] == 5  # lookup state stays in meta.json
    assert "raw" not in json.loads((d / "meta.json").read_text(encoding="utf-8"))["bib"]
    backups = list((tmp_path / "backups").rglob("meta.json"))
    assert len(backups) == 1 and json.loads(backups[0].read_text(encoding="utf-8"))["bib"]["raw"] == DBLP_SAM
    assert bib_store.migrate(L) == 0  # idempotent


def test_mcp_tools_take_no_bibliographic_content():
    pytest.importorskip("mcp")
    import asyncio

    import httpx

    from snowlit import mcp_server as M
    tools = asyncio.run(M.build(M.Snowlit(httpx.AsyncClient(base_url="http://localhost"))).list_tools())
    params = {p for t in tools for p in (t.input_schema.get("properties") or {})}
    assert not params & {"raw", "bibtex", "entry", "key", "citation_key", "title", "authors", "year", "venue",
                         "doi", "arxiv_id", "record", "fields"}


def _old_library(tmp_path, n=3):
    for i in range(n):
        d = tmp_path / "papers" / f"p_00000000000{i}"
        d.mkdir(parents=True)
        atomic_write_json(d / "meta.json", {
            "id": d.name, "title": f"Paper {i}", "authors": ["A"], "year": "2023", "arxiv_id": f"2304.0264{i}",
            "doi": "", "folders": [], "tags": [], "added_at": i, "has_pdf": False,
            "bib": {"raw": DBLP_SAM.replace("kirillov2023segment", f"key{i}"), "status": "dblp", "key": f"key{i}",
                    "source_url": "u", "is_preprint": False, "checked_at": 5}})


def _snapshot(L):
    return {p["id"]: (p["bib"]["raw"], p["bib"]["key"], p["arxiv_id"]) for p in L.papers()}


def test_interrupted_migration_resumes_to_the_same_result(tmp_path, monkeypatch):
    _old_library(tmp_path / "a")
    _old_library(tmp_path / "b")
    clean = Library(tmp_path / "b")
    bib_store.migrate(clean)
    L = Library(tmp_path / "a")
    real, calls = Library.save_meta, []

    def crash_on_second(self, meta):
        calls.append(meta["id"])
        if len(calls) == 2:
            raise OSError("power cut")
        return real(self, meta)

    monkeypatch.setattr(Library, "save_meta", crash_on_second)
    with pytest.raises(OSError):
        bib_store.migrate(L)
    monkeypatch.setattr(Library, "save_meta", real)
    assert L.format == 1 and not (tmp_path / "a" / "library.json").exists()  # not marked done
    bib_store.migrate(L)
    assert L.format == 3 and _snapshot(L) == _snapshot(clean)
    assert bib_store.migrate(L) == 0


def test_after_migration_meta_json_is_never_migrated_again(tmp_path):
    _old_library(tmp_path, 1)
    L = Library(tmp_path)
    bib_store.migrate(L)
    path = tmp_path / "papers" / "p_000000000000" / "meta.json"
    m = json.loads(path.read_text(encoding="utf-8"))
    m["bib"]["raw"] = "@misc{evil, title={x}}"
    atomic_write_json(path, m)  # old-layout data planted after the move
    assert bib_store.migrate(Library(tmp_path)) == 0
    assert Library(tmp_path).get("p_000000000000")["bib"]["key"] == "key0"


def test_a_newer_library_format_opens_read_only(tmp_path):
    L = Library(tmp_path)
    pid = L.create_paper({"title": "x"}, None)["id"]
    atomic_write_json(tmp_path / "library.json", {"format": 99})
    L2 = Library(tmp_path)
    assert L2.read_only and L2.get(pid)["title"] == "x"  # still readable
    for write in (lambda: L2.save_meta(L2.get(pid)), lambda: L2.create_paper({"title": "y"}, None),
                  lambda: bib_store.rename_key(L2, pid, "k"), lambda: L2.write_blob(pid, "ai/x", {})):
        with pytest.raises(ValueError):
            write()


def test_read_only_bits_are_optional(tmp_path):
    L = Library(tmp_path)
    L.bib_readonly_files = False
    pid = L.create_paper({"title": "x"}, None)["id"]
    assert os.stat(L.pdir(pid) / "bib.json").st_mode & stat.S_IWUSR


def test_a_new_record_is_written_once_with_the_user_s_corrections_and_pins(tmp_path, monkeypatch):
    """bib.json is written in one go: a failure or a sync client reading between two writes would see the entry
    without the user's corrections, how it was matched, or the kept preprint version."""
    from snowlit.bib.resolver import Resolved
    L = Library(tmp_path)
    p = L.create_paper({"title": "x"}, None)
    rec = {"type": "inproceedings", "title": "A Paper", "authors": ["Ann Lee"], "year": "2020",
           "booktitle": "Conf", "source": "dblp", "dblp_key": "conf/x/Lee20"}
    bib_store.apply_resolved(L, CFG, p, Resolved(rec, "dblp", "u"))
    bib_store.apply_edit(L, CFG, L.get(p["id"]), bib_store.UserEdit("title", "A Paper, Corrected"))
    written = []
    real = bib_store._write
    monkeypatch.setattr(bib_store, "_write", lambda path, data, lib: (written.append((path.name, data)),
                                                                       real(path, data, lib)))
    meta = bib_store.apply_resolved(L, CFG, L.get(p["id"]), Resolved(rec | {"pages": "1-2"}, "dblp", "u",
                                                                     match={"found_by": "user", "at": 1.0}))
    bibs = [d for name, d in written if name == "bib.json"]
    assert len(bibs) == 1
    assert bibs[0]["overrides"]["title"]["value"] == "A Paper, Corrected" and bibs[0]["match"]["found_by"] == "user"
    assert meta["title"] == "A Paper, Corrected"  # display fields follow the correction

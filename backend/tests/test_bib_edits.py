"""Roadmap 6 and 7: the user's corrections and the other versions of a work, kept apart from the fetched record."""
import json

import pytest

from snowlit.bib import bib_store
from snowlit.bib.bib_store import UserEdit, UserPaste
from snowlit.bib.resolver import Resolved
from snowlit.storage import Library

CFG = {"citekey_pattern": "{auth}{year}{title}", "protect_title": True}
ICCV = {"type": "inproceedings", "title": "Segment Anything", "authors": ["Alexander Kirillov", "Eric Mintun"],
        "year": "2023", "booktitle": "ICCV 2023", "pages": "3992-4003", "doi": "10.1109/ICCV51070.2023.00371",
        "source": "dblp", "dblp_key": "conf/iccv/KirillovMRMRGXW23"}
ARXIV = {"type": "misc", "title": "Segment Anything", "authors": ["Alexander Kirillov", "Eric Mintun"], "year": "2023",
         "eprint": "2304.02643", "primaryclass": "cs.CV", "source": "arxiv"}


@pytest.fixture
def paper(tmp_path):
    lib = Library(tmp_path)
    meta = lib.create_paper({"title": "Segment Anything", "arxiv_id": "2304.02643"}, None)
    meta = bib_store.apply_resolved(lib, CFG, meta, Resolved(dict(ICCV), "dblp", "https://dblp.org/rec/x"))
    return lib, meta


def test_a_correction_is_rendered_kept_apart_and_survives_a_relookup(paper):
    lib, meta = paper
    meta = lib.save_meta(bib_store.apply_edit(lib, CFG, meta, UserEdit("booktitle", "Proceedings of ICCV")))
    b = lib.get(meta["id"])["bib"]
    assert "booktitle = {Proceedings of {ICCV}}" in b["raw"] or "booktitle = {Proceedings of ICCV}" in b["raw"]
    assert b["record"]["booktitle"] == "ICCV 2023"                    # the record stays as fetched
    assert b["overrides"]["booktitle"]["replaced"] == "ICCV 2023" and lib.get(meta["id"])["venue"] == "Proceedings of ICCV"
    # a new record from the same source: the correction stays
    meta = bib_store.apply_resolved(lib, CFG, lib.get(meta["id"]), Resolved(dict(ICCV), "dblp", "https://dblp.org/rec/x"))
    assert "Proceedings of" in lib.get(meta["id"])["bib"]["raw"] and "source_changed" not in meta["bib"]["overrides"]["booktitle"]
    # the source changed what the user corrected: still the user's value, flagged for a look
    meta = bib_store.apply_resolved(lib, CFG, lib.get(meta["id"]), Resolved({**ICCV, "booktitle": "ICCV"}, "dblp", "x"))
    assert meta["bib"]["overrides"]["booktitle"]["source_changed"] == "ICCV"
    # the source now says what the user wrote: the correction is no longer needed
    meta = bib_store.apply_resolved(lib, CFG, lib.get(meta["id"]), Resolved({**ICCV, "booktitle": "Proceedings of ICCV"}, "dblp", "x"))
    assert meta["bib"]["overrides"] == {}
    # on disk: bib.json version 2 with the record untouched
    on_disk = json.loads((lib.pdir(meta["id"]) / "bib.json").read_text(encoding="utf-8"))
    assert on_disk["version"] == 3 and on_disk["record"]["booktitle"] == "Proceedings of ICCV"


def test_taking_a_correction_back_and_what_cannot_be_corrected(paper):
    lib, meta = paper
    key = meta["bib"]["key"]
    meta = bib_store.apply_edit(lib, CFG, meta, UserEdit("authors", "Alexander Kirillov and Eric Mintun and Nikhila Ravi"))
    assert "Nikhila Ravi" in meta["bib"]["raw"] and meta["authors"][-1] == "Nikhila Ravi" and meta["bib"]["key"] == key
    meta = bib_store.apply_edit(lib, CFG, meta, UserEdit("authors", None))
    assert "Nikhila" not in meta["bib"]["raw"] and meta["bib"]["overrides"] == {}
    with pytest.raises(ValueError):
        bib_store.apply_edit(lib, CFG, meta, UserEdit("doi", "10.1/x"))      # identifiers change by lookup only
    with pytest.raises(ValueError):
        bib_store.apply_edit(lib, CFG, meta, UserEdit("year", ""))            # a broken entry is never stored
    assert "year" in lib.get(meta["id"])["bib"]["raw"]
    with pytest.raises(TypeError):
        bib_store.apply_edit(lib, CFG, meta, {"field": "title", "value": "x"})  # typed input only
    pasted = bib_store.apply_paste(lib, CFG, lib.get(meta["id"]), UserPaste("@misc{k, title={T}, author={A}, year={2020}}"))
    with pytest.raises(ValueError):
        bib_store.apply_edit(lib, CFG, pasted, UserEdit("title", "U"))      # a pasted entry is edited by pasting


def test_upgrade_keeps_the_arxiv_version_and_the_arxiv_option(tmp_path):
    lib = Library(tmp_path)
    meta = lib.create_paper({"title": "Segment Anything", "arxiv_id": "2304.02643"}, None)
    meta = bib_store.apply_resolved(lib, CFG, meta, Resolved(dict(ARXIV), "arxiv", "https://arxiv.org/abs/2304.02643", True))
    meta = bib_store.apply_resolved(lib, CFG, meta, Resolved(dict(ICCV), "dblp", "https://dblp.org/rec/x"))
    v = meta["bib"]["versions"]
    assert [x["status"] for x in v] == ["arxiv"] and v[0]["record"]["eprint"] == "2304.02643"
    assert "eprint" not in meta["bib"]["raw"]                                # off by default: as before
    out = bib_store.render_entry_full({**CFG, "bib_arxiv": "eprint"}, lib.get(meta["id"]))[0]
    assert "eprint        = {2304.02643}" in out and "primaryClass  = {cs.CV}" in out and "@inproceedings" in out
    note = bib_store.render_entry_full({**CFG, "bib_arxiv": "note"}, lib.get(meta["id"]))[0]
    assert "note      = {arXiv:2304.02643}" in note
    # a preprint entry is never given the option's fields twice
    pre = lib.create_paper({"title": "Other", "arxiv_id": "2401.00001"}, None)
    pre = bib_store.apply_resolved(lib, CFG, pre, Resolved({**ARXIV, "title": "Other", "eprint": "2401.00001"}, "arxiv", "x", True))
    assert bib_store.render_entry_full({**CFG, "bib_arxiv": "note"}, lib.get(pre["id"]))[0].count("2401.00001") == 2


def test_field_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import server
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    L = server.lib()
    meta = L.create_paper({"title": "Segment Anything"}, None)
    bib_store.apply_resolved(L, server.cfg(), meta, Resolved(dict(ICCV), "dblp", "x"))
    r = tc.put(f"/api/papers/{meta['id']}/bib/field", json={"field": "pages", "value": "3992--4004"})
    assert r.status_code == 200 and r.json()["bib"]["overrides"]["pages"]["value"] == "3992--4004"
    assert tc.put(f"/api/papers/{meta['id']}/bib/field", json={"field": "doi", "value": "x"}).status_code >= 400
    assert tc.put(f"/api/papers/{meta['id']}/bib/field", json={"field": "pages"}).json()["bib"]["overrides"] == {}
    server._state.clear()

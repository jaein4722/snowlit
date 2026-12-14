from fastapi.testclient import TestClient
import pytest

from snowlit import config, server, storage
from snowlit.ai import features
from tests.test_core import make_pdf


def test_pdf_replacement_invalidates_derived_files_only(tmp_path):
    lib = storage.Library(tmp_path)
    pid = lib.create_paper({}, b"%PDF-old")["id"]
    caches = ["text", "references", "equations", "ai/equations", "ai/translate_blocks", "ai/translated_pdf",
              "ai/highlights", "ai/summary3", "ai/summary"]
    for blob in [*caches, "ai/chats", "ai/translation_notes", "annotations"]:
        lib.write_blob(pid, blob, {"value": 1})
    for name in ("translation.md", "translation.pdf"):
        lib.write_bytes(pid, name, b"old")
    lib.attach_pdf(pid, b"%PDF-new")
    assert lib.pdf_path(pid).read_bytes() == b"%PDF-new"
    assert all(lib.read_blob(pid, name) is None for name in caches)
    assert all(not lib.derived_path(pid, name).exists() for name in ("translation.md", "translation.pdf"))
    assert all(lib.read_blob(pid, name) for name in ("ai/chats", "ai/translation_notes", "annotations"))


def test_pdf_create_and_attach_use_atomic_replace(tmp_path, monkeypatch):
    lib = storage.Library(tmp_path)
    replace = storage.os.replace
    before = []
    def busy(src, dst):
        if dst.name == "paper.pdf":
            before.append(dst.read_bytes() if dst.exists() else None)
            if len(before) % 2:
                raise PermissionError()
        replace(src, dst)
    monkeypatch.setattr(storage.os, "replace", busy)
    monkeypatch.setattr(storage, "RETRY_DELAYS", (0.001,))
    pid = lib.create_paper({}, b"original")["id"]
    lib.attach_pdf(pid, b"replacement")
    assert before == [None, None, b"original", b"original"]
    assert lib.pdf_path(pid).read_bytes() == b"replacement"


def test_attach_missing_paper_is_404(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setattr(server, "_state", {})
    client = TestClient(server.app, base_url="http://localhost")
    result = client.post("/api/papers/p_000000000001/pdf", files={"file": ("p.pdf", b"%PDF-test")})
    assert result.status_code == 404 and not server.lib().papers()


@pytest.mark.parametrize("change", ["pdf", "restore"])
def test_in_flight_summary_cannot_repopulate_invalidated_cache(tmp_path, change):
    lib = storage.Library(tmp_path)
    pid = lib.create_paper({}, make_pdf())["id"]
    job = features.job_summary3(lib, config.DEFAULT, pid)
    if change == "pdf":
        lib.attach_pdf(pid, make_pdf())
    else:
        lib.delete_paper(pid)
        lib.restore_paper(pid)
    with pytest.raises((KeyError, ValueError)):
        job.finish("previous text", "local")
    assert lib.read_blob(pid, "ai/summary3") is None

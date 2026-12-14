"""Persisted settings stay independent of the active server's overrides."""
import json
import sys

import pytest
from fastapi.testclient import TestClient

from snowlit import config, secret_store, server


@pytest.mark.parametrize("source", ["env", "cli"])
def test_settings_save_preserves_shadowed_settings(tmp_path, monkeypatch, source):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setattr(server, "_state", {})
    c = config.load()
    c["library_dir"], c["server"]["token"] = str(tmp_path / "stored"), "saved-token"
    config.save(c)
    lib = str(tmp_path / "active")
    if source == "env":
        monkeypatch.setenv("SNOWLIT_LIBRARY", lib)
        monkeypatch.setenv("SNOWLIT_TOKEN", "runtime-token")
    else:
        monkeypatch.setattr(server, "_running", lambda base: True)
        monkeypatch.setattr(sys, "argv", ["snowlit", "--no-browser", "--library", lib, "--token", "runtime-token"])
        server.main()
    client = TestClient(server.app, base_url="http://localhost", headers={"x-snowlit-token": "runtime-token"})
    settings = client.get("/api/settings").json()
    assert settings["library_dir"] == lib
    settings["ui_language"] = "en"
    assert client.put("/api/settings", json=settings).json()["library_dir"] == lib
    disk = json.loads(config.config_path().read_text(encoding="utf-8"))
    assert disk["library_dir"] == str(tmp_path / "stored") and disk["ui_language"] == "en"
    assert secret_store.get("config:server.token") == "saved-token"


def test_failed_settings_replace_keeps_old_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    c = config.load()
    c["server"]["token"] = "saved-token"
    config.save(c)
    c["server"]["token"] = ""
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr(config, "atomic_write_json", fail)
    with pytest.raises(OSError):
        config.save(c)
    assert config.load()["server"]["token"] == "saved-token"

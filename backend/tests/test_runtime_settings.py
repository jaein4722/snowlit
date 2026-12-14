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


@pytest.mark.parametrize("source", ["env", "cli"])
@pytest.mark.parametrize("saved", [True, False])
def test_saving_one_setting_never_writes_launch_overrides(tmp_path, monkeypatch, source, saved):
    """Settings save one key at a time, and a renamed connection carries renamed_from: neither writes the
    library or the token the server was started with into config.json or the secret store."""
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setattr(server, "_state", {})
    c = config.load()
    if saved:
        c["library_dir"], c["server"]["token"] = str(tmp_path / "stored"), "saved-token-1234"
    c["providers"]["mine"] = {"type": "openai", "model": "m", "api_key": "sk-mine-1234567890",
                              "base_url": "https://a.example/v1"}
    config.save(c)
    stored_lib = json.loads(config.config_path().read_text(encoding="utf-8"))["library_dir"]
    lib = str(tmp_path / "active")
    if source == "env":
        monkeypatch.setenv("SNOWLIT_LIBRARY", lib)
        monkeypatch.setenv("SNOWLIT_TOKEN", "runtime-token-5678")
    else:
        monkeypatch.setattr(server, "_running", lambda base: True)
        monkeypatch.setattr(sys, "argv", ["snowlit", "--no-browser", "--library", lib, "--token", "runtime-token-5678"])
        server.main()
    client = TestClient(server.app, base_url="http://localhost", headers={"x-snowlit-token": "runtime-token-5678"})
    st = client.get("/api/settings").json()

    def put(body):
        r = client.put("/api/settings", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["library_dir"] == lib  # the running server keeps its overrides
        return r.json()
    put({"ui_language": "en"})                                        # one key, as the settings screen sends
    put({"server": st["server"]})                                     # the server block with its masked token
    put({"server": {**st["server"], "host": "127.0.0.1"}})            # another field of the same block
    put({"library_dir": lib})                                         # the shown library sent back as it is
    ps = {k: v for k, v in st["providers"].items() if k != "mine"}
    put({"providers": {**ps, "theirs": {**st["providers"]["mine"], "renamed_from": "mine"}}})

    disk = json.loads(config.config_path().read_text(encoding="utf-8"))
    assert disk["library_dir"] == stored_lib and disk["ui_language"] == "en"
    text = config.config_path().read_text(encoding="utf-8") + json.dumps({k: secret_store.get(k) for k in (
        "config:server.token", "config:providers.theirs.api_key", "config:providers.mine.api_key")})
    secrets_file = config.config_path().parent / "secrets.json"
    if secrets_file.exists():
        text += secrets_file.read_text(encoding="utf-8")
    assert lib not in text and "runtime-token-5678" not in text
    assert secret_store.get("config:server.token") == ("saved-token-1234" if saved else None)
    assert config.load_stored()["providers"]["theirs"]["api_key"] == "sk-mine-1234567890"  # the rename still worked
    assert client.get("/api/health").status_code == 200  # this browser still gets in with the launch token

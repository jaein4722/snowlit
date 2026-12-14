"""Settings in the OS's place (copied once from ~/.config/snowlit) and secrets in the OS secret store."""
import json
import os
import sys

import pytest

from snowlit import config, secret_store


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    for k in ("SNOWLIT_CONFIG", "FOLIO_CONFIG", "SNOWLIT_LIBRARY", "FOLIO_LIBRARY", "SNOWLIT_TOKEN", "FOLIO_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


def test_config_dir_follows_the_os(home, monkeypatch):
    if os.name == "nt":
        assert config.config_dir() == home / "AppData" / "Roaming" / "Snowlit"
        return
    monkeypatch.setattr(sys, "platform", "darwin")
    assert config.config_dir() == home / "Library" / "Application Support" / "Snowlit"
    monkeypatch.setattr(sys, "platform", "linux")
    assert config.config_dir() == home / ".config" / "snowlit"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg"))
    assert config.config_dir() == home / "xdg" / "snowlit"


def test_settings_and_keys_move_from_the_old_folder_once(home, monkeypatch):
    if os.name != "nt":
        monkeypatch.setattr(sys, "platform", "darwin")  # a new place that differs from ~/.config/snowlit
    old = home / ".config" / "snowlit"
    old.mkdir(parents=True)
    saved = {"bib_preset": "compact", "providers": {"or": {"type": "openai", "api_key": "sk-or-123456789"}},
             "jev": {"api_key": "env:OPENROUTER_API_KEY"}}
    (old / "config.json").write_text(json.dumps(saved), encoding="utf-8")
    c = config.load()
    assert c["bib_preset"] == "compact" and c["providers"]["or"]["api_key"] == "sk-or-123456789"
    new = config.config_dir() / "config.json"
    on_disk = json.loads(new.read_text(encoding="utf-8"))
    assert on_disk["providers"]["or"]["api_key"] == "store:config:providers.or.api_key"  # not the key itself
    assert on_disk["jev"]["api_key"] == "env:OPENROUTER_API_KEY"  # references stay as they are
    assert secret_store.get("config:providers.or.api_key") == "sk-or-123456789"
    assert json.loads((old / "config.json").read_text(encoding="utf-8")) == saved  # the old folder is untouched
    (old / "config.json").write_text(json.dumps({"bib_preset": "extended"}), encoding="utf-8")
    assert config.load()["bib_preset"] == "compact"  # copied once


def test_secrets_are_stored_apart_and_forgotten_with_their_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    c = config.load()
    c["providers"]["mine"] = {"type": "anthropic", "api_key": "sk-ant-abcdefgh1234"}
    c["server"]["token"] = "s3cret-token"
    config.save(c)
    text = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "sk-ant" not in text and "s3cret" not in text
    back = config.load()
    assert back["providers"]["mine"]["api_key"] == "sk-ant-abcdefgh1234" and back["server"]["token"] == "s3cret-token"
    assert config.masked(back)["providers"]["mine"]["api_key"] == "••••1234"
    del back["providers"]["mine"]
    config.save(back)
    assert secret_store.get("config:providers.mine.api_key") is None  # the deleted connection's key is gone
    assert secret_store.get("config:server.token") == "s3cret-token"


class FakeKeyring:
    priority = 5

    def __init__(self, broken=False):
        self.items, self.broken = {}, broken

    def get_password(self, service, name):
        return self.items.get((service, name))

    def set_password(self, service, name, value):
        if self.broken:
            raise RuntimeError("locked")
        assert len(value) <= secret_store.CHUNK + 20  # Windows: one credential holds 2560 bytes
        self.items[(service, name)] = value

    def delete_password(self, service, name):
        self.items.pop((service, name), None)


def test_os_store_splits_long_values_and_falls_back_to_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("SNOWLIT_SECRET_STORE", "auto")
    kr = FakeKeyring()
    monkeypatch.setattr(secret_store, "_backend", kr)
    long = "x" * 2600 + "end"  # a ChatGPT sign-in is longer than one Windows credential
    secret_store.set("chatgpt", long)
    assert secret_store.get("chatgpt") == long and secret_store.where() == "keyring"
    assert ("Snowlit", "chatgpt#2") in kr.items and not (tmp_path / "secrets.json").exists()
    secret_store.set("chatgpt", "short")
    assert secret_store.get("chatgpt") == "short" and ("Snowlit", "chatgpt#0") not in kr.items  # parts cleaned
    secret_store.delete("chatgpt")
    assert kr.items == {}
    monkeypatch.setattr(secret_store, "_backend", FakeKeyring(broken=True))
    secret_store.set("config:server.token", "tok")  # the store refused: kept in the file instead of lost
    assert json.loads((tmp_path / "secrets.json").read_text(encoding="utf-8")) == {"config:server.token": "tok"}


def test_saving_settings_writes_the_os_store_only_when_a_secret_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("SNOWLIT_SECRET_STORE", "auto")
    kr = FakeKeyring()
    writes = []
    real_set = kr.set_password
    kr.set_password = lambda service, name, value: (writes.append(name), real_set(service, name, value))
    monkeypatch.setattr(secret_store, "_backend", kr)
    cfg = config.load()
    cfg["providers"]["mine"] = {"type": "anthropic", "api_key": "sk-ant-abcdefgh1234"}
    config.save(cfg)
    assert writes == ["config:providers.mine.api_key"]
    cfg = config.load()
    cfg["bib_authors"] = "last_first"  # another setting changes: the key is not written again
    config.save(cfg)
    assert writes == ["config:providers.mine.api_key"]
    cfg["providers"]["mine"]["api_key"] = "sk-ant-new-56789012"
    config.save(cfg)
    assert writes[-1] == "config:providers.mine.api_key" and len(writes) == 2
    assert config.load()["providers"]["mine"]["api_key"] == "sk-ant-new-56789012"

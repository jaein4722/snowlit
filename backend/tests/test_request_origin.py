"""Local API clients and browser origin checks."""
import pytest
from fastapi.testclient import TestClient

from snowlit import server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "library"))
    monkeypatch.setattr(server, "_state", {})
    return TestClient(server.app, base_url="http://localhost:8765")


@pytest.mark.parametrize("origin", ["https://example.org", "null", "http://localhost.example.org"])
def test_foreign_origins_cannot_change_library(client, origin):
    result = client.post("/api/folders", json={"name": "Reading"}, headers={"Origin": origin})
    assert result.status_code == 403
    assert client.get("/api/folders").json() == []


@pytest.mark.parametrize("origin", [None, "http://localhost:8765", "http://127.0.0.1:5173",
                                    "chrome-extension://" + "a" * 32])
def test_reader_extension_and_native_client_requests(client, origin):
    headers = {"Origin": origin} if origin else {}
    assert client.post("/api/folders", json={"name": "Reading"}, headers=headers).status_code == 200
    paper = server.lib().create_paper({}, None)["id"]
    assert client.post(f"/api/papers/{paper}/chats", headers=headers).status_code == 200
    assert client.post(f"/api/papers/{paper}/pdf", files={"file": ("p.pdf", b"%PDF-test")}, headers=headers).is_success


@pytest.mark.parametrize("headers", [{"Content-Type": "text/plain"}, {}])
def test_json_requests_require_json_content_type(client, headers):
    result = client.put("/api/settings", content=b'{"ui_language":"en"}', headers=headers)
    assert result.status_code == 415
    assert client.get("/api/settings").json()["ui_language"] == "auto"


def test_token_protected_reader_can_use_its_own_origin(client, monkeypatch):
    monkeypatch.setenv("SNOWLIT_TOKEN", "reader-token")
    origin = "https://snowlit.example:8765"
    with TestClient(server.app, base_url=origin) as remote:
        response = remote.post("/api/folders", json={"name": "Reading"},
                               headers={"origin": origin, "x-snowlit-token": "reader-token"})
    assert response.status_code == 200

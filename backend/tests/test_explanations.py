"""Selection explanations are kept with the paper: written when the answer finishes, listed, deleted."""
import base64
import json

import pytest

from tests.test_translation import two_paragraph_pdf


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from fastapi.testclient import TestClient
    from snowlit import config, server
    from snowlit.ai import providers as P
    mode = {"answer": "It defines the model."}

    class Fake(P.Provider):
        kind = "fake"

        async def stream(self, system, messages, images=None, max_tokens=4000):
            if mode["answer"] is None:
                raise P.ProviderError("the fake AI failed")
            yield {"t": "delta", "text": mode["answer"]}

    monkeypatch.setitem(P.TYPES, "fake", Fake)
    server._state.clear()
    c = config.load()
    c["providers"]["fake"] = {"type": "fake", "model": "fake-model-1"}
    c["features"]["explain"] = "fake"
    config.save(c)
    server._state.clear()
    tc = TestClient(server.app, base_url="http://localhost")
    p = server.lib().create_paper({"title": "Segment Anything"}, two_paragraph_pdf())
    yield tc, p["id"], mode, server
    server._state.clear()


def events(tc, url, body):
    return [json.loads(x) for x in tc.post(url, json=body).text.splitlines() if x.strip()]


def kept(tc, pid):
    return (tc.get(f"/api/papers/{pid}/ai").json()["explanations"] or {}).get("items", [])


def test_explanation_is_kept_listed_and_deleted(client):
    tc, pid, _, server = client
    ev = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "We propose a promptable model.", "page": 1})
    assert ev[-1]["t"] == "done"
    e = ev[-1]["result"]
    assert e["id"].startswith("e_") and e["kind"] == "text" and e["source"] == "We propose a promptable model."
    assert e["page"] == 1 and e["text"] == "It defines the model." and e["provider"] == "fake"
    assert e["model"] == "fake-model-1" and e["at"] > 0
    assert (server.lib().pdir(pid) / "ai" / "explanations.json").exists()
    assert kept(tc, pid) == [e]
    assert tc.delete(f"/api/papers/{pid}/explanations/{e['id']}").json() == {"ok": True}
    assert kept(tc, pid) == []


def test_explain_again_replaces_the_earlier_answer(client):
    tc, pid, mode, _ = client
    first = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "A passage.", "page": 1})[-1]["result"]
    other = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "Another passage.", "page": 1})[-1]["result"]
    mode["answer"] = "A better answer."
    again = events(tc, f"/api/papers/{pid}/stream/explain",
                   {"text": "A passage.", "page": 1, "replace": first["id"]})[-1]["result"]
    assert [x["id"] for x in kept(tc, pid)] == [again["id"], other["id"]] and again["text"] == "A better answer."


def test_region_is_kept_by_its_rectangle_not_its_image(client):
    tc, pid, _, server = client
    img = base64.b64encode(b"\x89PNG fake image bytes").decode()
    e = events(tc, f"/api/papers/{pid}/stream/explain",
               {"text": "(image of the selected region)", "page": 1, "image": img, "rect": [0.1, 0.2, 0.5, 0.25]})[-1]["result"]
    assert e["kind"] == "region" and e["source"] == "" and e["rect"] == [0.1, 0.2, 0.5, 0.25]
    raw = (server.lib().pdir(pid) / "ai" / "explanations.json").read_text(encoding="utf-8")
    assert img not in raw and "image" not in json.loads(raw)["items"][0]
    bad = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "x", "page": 1, "image": img, "rect": [0, 0, 7]})[-1]["result"]
    assert bad["kind"] == "region" and bad["rect"] is None


def test_failed_or_empty_answers_are_not_kept(client):
    tc, pid, mode, _ = client
    mode["answer"] = None
    ev = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "A passage.", "page": 1})
    assert ev[-1]["t"] == "error" and "fake AI failed" in ev[-1]["message"]
    mode["answer"] = "   "
    assert events(tc, f"/api/papers/{pid}/stream/explain", {"text": "A passage.", "page": 1})[-1]["t"] == "error"
    assert kept(tc, pid) == []


def test_non_streaming_explain_is_kept_too(client):
    tc, pid, _, _ = client
    r = tc.post(f"/api/papers/{pid}/ai/explain", json={"text": "A passage.", "page": 2}).json()
    assert r["source"] == "A passage." and kept(tc, pid) == [r]


def test_explanations_never_reach_bibliographic_data(client):
    tc, pid, _, server = client
    before = (server.lib().pdir(pid) / "bib.json").read_bytes() if (server.lib().pdir(pid) / "bib.json").exists() else None
    events(tc, f"/api/papers/{pid}/stream/explain", {"text": "Published at CVPR 2031 by Someone.", "page": 1})
    after = (server.lib().pdir(pid) / "bib.json").read_bytes() if (server.lib().pdir(pid) / "bib.json").exists() else None
    assert before == after


def test_deleting_while_another_is_saved_loses_neither(client, monkeypatch):
    """The store is read and written under the paper's lock once the model has answered."""
    import threading
    import time
    from snowlit.ai import features
    tc, pid, _, server = client
    lib = server.lib()
    old = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "Old passage.", "page": 1})[-1]["result"]
    read, deleter = lib.read_blob, []
    def racing_read(p, name, default=None):
        out = read(p, name, default)
        if name == "ai/explanations" and not deleter:   # the save has read the store: delete the old one now
            deleter.append(threading.Thread(target=features.delete_explanation, args=(lib, pid, old["id"])))
            deleter[0].start()
            time.sleep(0.2)
        return out
    monkeypatch.setattr(lib, "read_blob", racing_read)
    new = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "New passage.", "page": 1})[-1]["result"]
    deleter[0].join(5)
    monkeypatch.setattr(lib, "read_blob", read)
    assert [e["id"] for e in kept(tc, pid)] == [new["id"]]


@pytest.mark.parametrize("change", ["trash", "trash+restore", "pdf"])
def test_answer_for_a_paper_changed_meanwhile_is_not_kept(client, monkeypatch, change):
    """Trashed: the folder is not recreated. Trashed and restored, or given a new PDF: the answer is for a
    paper that is gone, so it is dropped (as translation notes are)."""
    tc, pid, mode, server = client
    lib = server.lib()
    from snowlit.ai import providers as P
    from tests.test_core import make_pdf
    class Changing(P.Provider):
        kind = "fake"
        async def stream(self, system, messages, images=None, max_tokens=4000):
            if change == "pdf":
                lib.attach_pdf(pid, make_pdf())
            else:
                lib.delete_paper(pid)
                if change == "trash+restore":
                    lib.restore_paper(pid)
            yield {"t": "delta", "text": "An answer."}
    monkeypatch.setitem(P.TYPES, "fake", Changing)
    ev = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "A passage.", "page": 1})
    assert ev[-1]["t"] == "error"
    assert lib.pdir(pid).exists() == (change != "trash")
    assert not (lib.pdir(pid) / "ai" / "explanations.json").exists()
    assert not (lib.root / "trash" / pid / "ai" / "explanations.json").exists()


def test_explain_endpoints_follow_the_request_rules(client):
    """What the reader sends passes: a JSON body, and a DELETE with no body. A body of another type, or a
    request from a foreign page, is refused before anything is kept."""
    tc, pid, _, _ = client
    url = f"/api/papers/{pid}/stream/explain"
    body = json.dumps({"text": "A passage.", "page": 1})
    assert tc.post(url, content=body, headers={"content-type": "text/plain"}).status_code == 415
    assert tc.post(url, json={"text": "A passage.", "page": 1}, headers={"origin": "https://evil.example"}).status_code == 403
    assert kept(tc, pid) == []
    e = events(tc, url, {"text": "A passage.", "page": 1})[-1]["result"]
    assert tc.delete(f"/api/papers/{pid}/explanations/{e['id']}", headers={"origin": "https://evil.example"}).status_code == 403
    assert tc.delete(f"/api/papers/{pid}/explanations/{e['id']}").status_code == 200 and kept(tc, pid) == []


def test_explanation_keeps_the_model_and_effort_that_answered(client):
    # the feature's own model and effort (AI settings, per feature) are what answered, not the connection's model
    tc, pid, _, server = client
    from snowlit import config
    c = config.load()
    c["feature_models"] = {"explain": {"model": "fake-model-big", "effort": "high"}}
    config.save(c)
    server._state.clear()
    e = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "A passage.", "page": 1})[-1]["result"]
    assert e["provider"] == "fake" and e["model"] == "fake-model-big" and e["effort"] == "high"
    assert kept(tc, pid) == [e]


def test_explain_in_a_read_only_library_does_not_call_the_model(client, monkeypatch):
    tc, pid, _, server = client
    from snowlit.ai import features
    from snowlit.storage import FORMAT, atomic_write_json
    called = []
    monkeypatch.setattr(features, "make_provider", lambda conf: called.append(conf))
    atomic_write_json(server.lib().root / "library.json", {"format": FORMAT + 1})
    server._state.clear()
    ev = events(tc, f"/api/papers/{pid}/stream/explain", {"text": "A passage.", "page": 1})
    assert ev[-1]["t"] == "error" and called == []
    assert tc.post(f"/api/papers/{pid}/ai/explain", json={"text": "A passage.", "page": 1}).status_code == 409
    assert called == []


def test_explain_again_needs_the_explanation_it_replaces(client):
    """Deleted meanwhile (another tab), or already replaced by a parallel "explain again": the answer is dropped
    with an in-band message, never added as a second copy."""
    tc, pid, _, _ = client
    url = f"/api/papers/{pid}/stream/explain"
    first = events(tc, url, {"text": "A passage.", "page": 1})[-1]["result"]
    tc.delete(f"/api/papers/{pid}/explanations/{first['id']}")
    lines = tc.post(url, json={"text": "A passage.", "page": 1, "replace": first["id"]}, headers={"x-snowlit-lang": "en"})
    ev = [json.loads(x) for x in lines.text.splitlines() if x.strip()]
    assert ev[-1]["t"] == "error" and "was deleted" in ev[-1]["message"] and kept(tc, pid) == []
    second = events(tc, url, {"text": "A passage.", "page": 1})[-1]["result"]
    again = events(tc, url, {"text": "A passage.", "page": 1, "replace": second["id"]})[-1]["result"]
    late = events(tc, url, {"text": "A passage.", "page": 1, "replace": second["id"]})   # the parallel one
    assert late[-1]["t"] == "error"
    assert [e["id"] for e in kept(tc, pid)] == [again["id"]]


def test_explain_again_keeps_the_place_in_the_list(client):
    tc, pid, _, _ = client
    url = f"/api/papers/{pid}/stream/explain"
    a, b = (events(tc, url, {"text": t, "page": 1})[-1]["result"] for t in ("First.", "Second."))
    again = events(tc, url, {"text": "First.", "page": 1, "replace": a["id"]})[-1]["result"]
    assert [e["id"] for e in kept(tc, pid)] == [again["id"], b["id"]]


def test_asking_again_with_another_model_runs_once_and_changes_no_setting(client):
    """The reader picks a connection and model for one paper's request; the answer names them, settings stay."""
    tc, pid, _, server = client
    from snowlit import config
    c = config.load()
    c["providers"]["fake2"] = {"type": "fake", "model": "fake-model-2"}
    config.save(c)
    server._state.clear()
    before = config.load()
    url = f"/api/papers/{pid}/stream/explain"
    e = events(tc, url, {"text": "A passage.", "page": 1, "use": {"connection": "fake2", "model": "vendor/big-1.5", "effort": "low"}})[-1]["result"]
    assert (e["provider"], e["model"], e["effort"]) == ("fake2", "vendor/big-1.5", "low")
    plain = events(tc, url, {"text": "Another passage.", "page": 1})[-1]["result"]
    assert (plain["provider"], plain["model"]) == ("fake", "fake-model-1")  # the next request is as set
    assert config.load() == before
    s3 = tc.post(f"/api/papers/{pid}/ai/summary3?force=true", json={"use": {"connection": "fake2", "model": ""}}).json()
    assert s3["provider"] == "fake2" and s3["model"] == "fake-model-2"  # empty model: the connection's own


def test_a_chosen_model_must_be_a_known_connection_and_a_plain_name(client):
    tc, pid, _, _ = client
    url = f"/api/papers/{pid}/stream/explain"
    for use in ({"connection": "nope", "model": "m"}, {"connection": "fake", "model": "m --dangerous"},
                {"connection": "fake", "model": "-flag"}, {"connection": "fake", "model": "m", "effort": "high; rm"}):
        ev = events(tc, url, {"text": "A passage.", "page": 1, "use": use})
        assert ev[-1]["t"] == "error", use
    assert kept(tc, pid) == []
    assert tc.post(f"/api/papers/{pid}/ai/summary3", json={"use": {"connection": "nope"}}).status_code == 400

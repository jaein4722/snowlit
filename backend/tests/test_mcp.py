"""`snowlit mcp`: tools are a thin client of the Snowlit HTTP API (driven here through ASGITransport)."""
import asyncio

import httpx
import pytest

from snowlit import mcp_server as M
from tests.test_core import DBLP_SAM, make_pdf


@pytest.fixture
def snowlit(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setenv("SNOWLIT_LIBRARY", str(tmp_path / "lib"))
    from snowlit import config, server
    server._state.clear()
    c = config.load()
    c["providers"]["echo"] = {"type": "echo"}
    c["features"] = {k: "echo" for k in c["features"]}
    config.save(c)
    server._state.clear()
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://localhost")
    return M.Snowlit(client), server


def run(coro):
    return asyncio.run(coro)


def test_library_text_bibtex_and_card(snowlit):
    f, server = snowlit
    p = server.lib().create_paper({"title": "Segment Anything", "authors": ["Alexander Kirillov"]}, make_pdf())
    pid = p["id"]
    rows = run(M.search_papers(f, "segment"))
    assert rows["total"] == 1 and rows["papers"][0]["id"] == pid
    t = run(M.read_text(f, pid, pages="1"))
    assert t["total_pages"] >= 1 and t["pages"][0]["page"] == 1 and not t["truncated"]
    card = run(M.paper_card(f, pid))
    assert card.startswith("# Segment Anything") and "Missing: summary3, summary, highlights" in card
    async def put_bib():
        await f.c.put(f"/api/papers/{pid}/bib", json={"raw": DBLP_SAM})
    run(put_bib())
    assert "@inproceedings{kirillov2023segment" in run(M.get_bibtex(f, pid))
    card = run(M.paper_card(f, pid, generate=True))
    assert "[echo]" in card and "Generated now: summary3 (echo)" in card and "kirillov2023segment" in card
    assert run(M.get_ai_results(f, pid))["summary3"]["provider"] == "echo"


def test_card_and_results_show_kept_explanations(snowlit):
    f, server = snowlit
    pid = server.lib().create_paper({"title": "T"}, make_pdf())["id"]
    assert "Reader's explanations" not in run(M.paper_card(f, pid))
    async def explain():
        await f.c.post(f"/api/papers/{pid}/ai/explain", json={"text": "A promptable model.", "page": 2})
        await f.c.post(f"/api/papers/{pid}/ai/explain", json={"text": "(region)", "page": 3, "image": "aGk=",
                                                               "rect": [0.1, 0.1, 0.5, 0.2]})
    run(explain())
    card = run(M.paper_card(f, pid))
    assert '## Reader\'s explanations' in card and '### p. 2: "A promptable model."' in card
    assert "### p. 3: a captured region" in card and card.index("p. 3:") < card.index("p. 2:")  # newest first
    assert "explanations" not in card.split("Missing:")[-1]
    items = run(M.get_ai_results(f, pid))["explanations"]["items"]
    assert [e["page"] for e in items] == [2, 3] and items[0]["provider"] == "echo"


def test_ask_keeps_one_conversation(snowlit):
    f, server = snowlit
    pid = server.lib().create_paper({"title": "T"}, make_pdf())["id"]
    a = run(M.ask_paper(f, pid, "What is the main idea?"))
    b = run(M.ask_paper(f, pid, "And the limitation?", chat_id=a["chat_id"]))
    assert a["chat_id"] == b["chat_id"] and b["answer"] and b["provider"] == "echo"
    chats = run(f.call("GET", f"/api/papers/{pid}/chats"))
    assert len(chats) == 1 and len(chats[0]["messages"]) == 4


def test_errors_are_short_and_actionable(snowlit):
    f, _ = snowlit
    with pytest.raises(RuntimeError, match="Snowlit:"):
        run(M.get_paper(f, "p_missing"))
    down = M.Snowlit(httpx.AsyncClient(base_url="http://127.0.0.1:9"))
    with pytest.raises(M.SnowlitUnavailable, match="Start it with `snowlit`"):
        run(M.search_papers(down))


def test_tool_surface_is_pinned_and_has_no_bib_editing():
    pytest.importorskip("mcp")
    server = M.build(M.Snowlit(httpx.AsyncClient(base_url="http://localhost")))
    tools = run(server.list_tools())
    assert sorted(t.name for t in tools) == sorted(M.TOOLS)
    assert not {"put_bib", "rename_key", "accept_dblp", "delete_paper", "settings"} & {t.name for t in tools}
    get = next(t for t in tools if t.name == "get_paper")
    assert list(get.input_schema["properties"]) == ["paper_id"]  # the client argument is bound, not exposed
    assert next(t for t in tools if t.name == "read_text").annotations.read_only_hint


def test_identifier_operations_cannot_retarget_or_overwrite(snowlit):
    """Swapping a paper's DOI for another paper's would pass any integrity check, so no MCP route may
    change identifiers, re-resolve takes only the paper id, and import never touches an existing paper."""
    pytest.importorskip("mcp")
    f, server = snowlit
    tools = {t.name: t for t in run(M.build(f).list_tools())}
    assert list(tools["resolve_bibliography"].input_schema["properties"]) == ["paper_id"]
    assert set(tools["import_paper"].input_schema["properties"]) == {"query", "folder_id"}
    L = server.lib()
    p = L.create_paper({"title": "Segment Anything", "arxiv_id": "2304.02643"}, make_pdf())
    async def put_bib():
        await f.c.put(f"/api/papers/{p['id']}/bib", json={"raw": DBLP_SAM})
    run(put_bib())
    before = L.get(p["id"])
    out = run(M.import_paper(f, "https://arxiv.org/abs/2304.02643"))  # the same paper again
    assert out["duplicate"] and f"`{p['id']}`" in out["card"]
    after = L.get(p["id"])
    assert after["bib"] == before["bib"] and after["arxiv_id"] == "2304.02643" and len(L.papers()) == 1

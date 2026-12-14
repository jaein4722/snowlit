"""The review actions ask a decision model or a source and then save (review.py). Like every await-then-save path,
the paper is read again under its lock when the answer arrives: a paper trashed meanwhile is not brought back, and an
answer about a paper whose identifiers, entry or review changed meanwhile is dropped."""
import httpx
import pytest

from snowlit import review, service
from snowlit.bib import bib_store
from snowlit.bib.resolver import Resolver
from snowlit.storage import Library
from tests.dblp_fake import FakeDblp, replay
from tests.test_review import (CFG, LIVE, OR_URL, OTHER, OURS, RECORDS, VIDEO, arxiv_feed, cand, net, noul, paper, pick,
                               run)


def answering(during, answer):
    """A decision API answer given after `during()` ran (the user acting while the model is asked)."""
    def handler(body):
        during()
        return httpx.Response(200, json=answer)
    return handler


def moved(lib: Library, pid: str):
    return lambda: bib_store.set_identifiers(lib, lib.get(pid), source="user", doi="10.5555/another-paper")


def assert_in_trash_only(tmp_path, pid):
    assert not (tmp_path / "lib" / "papers" / pid).exists()
    assert (tmp_path / "lib" / "trash" / pid / "bib.json").exists()


# ---------------- "Check with <model>" ----------------
def test_a_check_answered_after_keep_as_is_is_dropped(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    with pytest.raises(ValueError):
        run(review.check(lib, CFG, pid, net([answering(lambda: review.keep(lib, pid), noul(0.2))])))
    assert lib.get(pid)["bib"]["review"]["state"] == "kept"  # the user's later choice stands


def test_a_check_for_a_paper_trashed_meanwhile_does_not_bring_it_back(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    with pytest.raises(KeyError):
        run(review.check(lib, CFG, pid, net([answering(lambda: lib.delete_paper(pid), noul(0.97))])))
    assert_in_trash_only(tmp_path, pid)


def test_a_check_for_identifiers_changed_meanwhile_is_dropped(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    with pytest.raises(ValueError):
        run(review.check(lib, CFG, pid, net([answering(moved(lib, pid), noul(0.97))])))
    assert (lib.get(pid)["bib"].get("review") or {}).get("state") != "confirmed"


def test_a_key_renamed_during_a_check_stays(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    m = run(review.check(lib, CFG, pid, net([answering(lambda: bib_store.rename_key(lib, pid, "renamedMeanwhile"),
                                                       noul(0.97))])))
    assert m["bib"]["review"]["state"] == "confirmed" and lib.get(pid)["bib"]["key"] == "renamedMeanwhile"


# ---------------- "Let <model> decide" ----------------
def _choose():
    return {"state": "choose", "ours": OURS, "candidates": [cand("conf/x/Y23", VIDEO), cand("conf/y/Z24", OTHER)]}


def test_a_pick_for_identifiers_changed_meanwhile_is_not_written(tmp_path):
    lib, pid = paper(tmp_path, state=_choose())
    with pytest.raises(ValueError):
        run(review.let_model_decide(lib, CFG, pid, net([answering(moved(lib, pid), pick("c2", {"c2": 0.99}))])))
    assert lib.get(pid)["bib"]["record"]["dblp_key"] == "conf/x/Y23"


def test_a_pick_for_a_paper_trashed_meanwhile_does_not_bring_it_back(tmp_path):
    lib, pid = paper(tmp_path, state=_choose())
    with pytest.raises(KeyError):
        run(review.let_model_decide(lib, CFG, pid, net([answering(lambda: lib.delete_paper(pid),
                                                                  pick("c2", {"c2": 0.99}))])))
    assert_in_trash_only(tmp_path, pid)


# ---------------- "Use this one" (the record fetched from dblp) ----------------
def test_use_after_the_list_changed_meanwhile_is_dropped(tmp_path):
    lib, pid = paper(tmp_path, state=_choose())
    inner = net()

    async def fetch_while_user_keeps(*a, **kw):
        review.keep(lib, pid)  # the user answered the prompt another way while the record was fetched
        return await real(*a, **kw)
    real = Resolver(inner)._dblp_resolved
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Resolver, "_dblp_resolved", lambda self, *a, **kw: fetch_while_user_keeps(*a, **kw))
        with pytest.raises(ValueError):
            run(review.use(lib, CFG, pid, "conf/y/Z24", inner))
    m = lib.get(pid)
    assert m["bib"]["record"]["dblp_key"] == "conf/x/Y23" and m["bib"]["review"]["state"] == "kept"


# ---------------- "Revert" to the arXiv record ----------------
def _doubted_with_arxiv(tmp_path):
    return paper(tmp_path, arxiv_id="1406.2661", state={"state": "doubted", "ours": OURS})


def arxiv_net(during):
    def handler(req):
        if "export.arxiv.org" in str(req.url):
            during()
            return arxiv_feed(req)
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_a_revert_for_a_paper_trashed_meanwhile_does_not_bring_it_back(tmp_path):
    lib, pid = _doubted_with_arxiv(tmp_path)
    assert review.revert_target(lib.get(pid)) == "arxiv"
    with pytest.raises(KeyError):
        run(review.revert(lib, CFG, pid, arxiv_net(lambda: lib.delete_paper(pid))))
    assert_in_trash_only(tmp_path, pid)


def test_a_revert_for_identifiers_changed_meanwhile_is_dropped(tmp_path):
    lib, pid = _doubted_with_arxiv(tmp_path)
    with pytest.raises(ValueError):
        run(review.revert(lib, CFG, pid, arxiv_net(moved(lib, pid))))
    assert lib.get(pid)["bib"]["record"]["dblp_key"] == "conf/x/Y23"


def test_a_key_renamed_during_a_revert_stays(tmp_path):
    lib, pid = _doubted_with_arxiv(tmp_path)
    m = run(review.revert(lib, CFG, pid, arxiv_net(lambda: bib_store.rename_key(lib, pid, "renamedMeanwhile"))))
    assert m["bib"]["status"] == "arxiv" and m["bib"]["key"] == "renamedMeanwhile"


# ---------------- check_every during a lookup ----------------
def test_a_lookup_checked_by_the_model_for_identifiers_changed_meanwhile_is_dropped(tmp_path):
    every = {**LIVE, "decisions": {**LIVE["decisions"], "verify": {**LIVE["decisions"]["verify"], "check_every": True}}}
    lib = Library(tmp_path / "lib")
    pid = lib.create_paper({"title": "Auto-Encoding Variational Bayes", "arxiv_id": "1312.6114",
                            "authors": ["Diederik P. Kingma", "Max Welling"], "year": ""}, None)["id"]

    def decide(req):
        moved(lib, pid)()
        return httpx.Response(200, json=noul(0.97))

    async def go():
        async with replay("versions_live.json", overrides={OR_URL: decide, "export.arxiv.org": arxiv_feed}) as c:
            return await service.resolve_bib(lib, every, pid, client=c)
    run(go())
    b = lib.get(pid).get("bib") or {}
    assert not b.get("record") and not b.get("review")  # neither the record nor the model's answer went in


def test_a_lookup_answered_after_keep_as_is_leaves_the_kept_record(tmp_path):
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    fake, kept = FakeDblp(dict(RECORDS)), []

    def handler(req):
        if not kept:  # the user keeps the entry while the lookup runs
            kept.append(review.keep(lib, pid))
        if str(req.url).startswith("https://sparql.dblp.org/"):
            return fake.response(req)
        return httpx.Response(404)
    run(service.resolve_bib(lib, CFG, pid, httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    b = lib.get(pid)["bib"]
    assert bib_store.pinned(b) and b["review"]["state"] == "kept"


def test_keep_and_a_folder_change_at_once_both_stay(tmp_path, monkeypatch):
    """Sync handlers run in the threadpool: "Keep as is" reads, changes and saves under the paper's lock, so a folder
    change made by another request at the same moment is not lost."""
    import threading
    lib, pid = paper(tmp_path, state={"state": "check", "ours": OURS})
    read, moved_in = threading.Event(), threading.Event()
    real = review.pin_choice

    def slow_pin(*a, **kw):  # keep has read the paper; the other request tries to write now
        read.set()
        moved_in.wait(1)
        return real(*a, **kw)
    monkeypatch.setattr(review, "pin_choice", slow_pin)

    def move():
        read.wait(5)
        with lib.locked(pid):  # as the PATCH handler does
            m = lib.get(pid)
            m["folders"] = ["f1"]
            lib.save_meta(m)
        moved_in.set()
    t = threading.Thread(target=move)
    t.start()
    review.keep(lib, pid)
    t.join(5)
    m = lib.get(pid)
    assert m["folders"] == ["f1"] and m["bib"]["review"]["state"] == "kept"


def test_a_lookup_answered_after_a_second_paste_leaves_the_newer_paste(tmp_path, monkeypatch):
    """A pasted entry has no record: its content is the text itself, so a newer paste (same identifiers, another
    title) is a change the old lookup's answer must not overwrite."""
    from snowlit.bib.resolver import Resolved
    lib = Library(tmp_path / "lib")
    pid = lib.create_paper({"title": "One"}, None)["id"]

    def paste(title):
        lib.save_meta(bib_store.apply_paste(lib, CFG, lib.get(pid), bib_store.UserPaste("@misc{k,title={" + title + "}}")))
    paste("One")

    async def resolving(self, *a, **kw):
        paste("Two")  # the user pastes again while the sources answer
        rec = {"type": "inproceedings", "title": VIDEO["title"], "authors": VIDEO["authors"], "year": "2023",
               "booktitle": "X", "venue_short": "X", "dblp_key": "conf/x/Y23", "source": "dblp"}
        return Resolved(rec, "dblp", "https://dblp.org/rec/conf/x/Y23", False)
    monkeypatch.setattr(Resolver, "resolve", resolving)
    run(service.resolve_bib(lib, CFG, pid, client=httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(404)))))
    b = lib.get(pid)["bib"]
    assert b["status"] == "manual" and "{Two}" in b["raw"]


def test_the_snapshot_ignores_only_the_citation_key():
    a = {"bib": {"status": "manual", "raw": "@misc{one,\n title={T}}", "record": None}}
    assert review.answered_for(a) == review.answered_for({"bib": {**a["bib"], "raw": "@misc{renamed,\n title={T}}"}})
    assert review.answered_for(a) != review.answered_for({"bib": {**a["bib"], "raw": "@misc{one,\n title={U}}"}})

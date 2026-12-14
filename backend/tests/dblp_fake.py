"""Small stand-ins for dblp's SPARQL service and for replaying recorded live responses."""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

FIXTURES = Path(__file__).parent / "fixtures"
BT = "http://purl.org/net/nknouf/ns/bibtex#"


def _bindings(rows):
    return {"head": {"vars": []}, "results": {"bindings": [
        {k: {"type": "literal", "value": str(v)} for k, v in r.items() if v not in (None, "")} for r in rows]}}


def _norm(s):
    return re.findall(r"[a-z0-9]+", s.lower())


class FakeDblp:
    """Answers the query shapes snowlit.bib.dblp sends, from a dict of records:
    key -> {title, type: Inproceedings|Article, year, venue, authors, pages, procTitle, doi, ee, ...}."""

    def __init__(self, records: dict | None = None, down: bool = False):
        self.records = records or {}
        self.down = down
        self.queries: list[str] = []

    def _informal(self, k: str) -> str:
        r = self.records.get(k, {})
        corr_preprint = k.startswith("journals/corr/") and r.get("venue", "CoRR") in ("", "CoRR")
        return "https://dblp.org/rdf/schema#Informal" if (corr_preprint or r.get("informal")) else ""

    def response(self, req: httpx.Request) -> httpx.Response:
        if self.down:  # what dblp's anti-bot wall looks like to a program
            return httpx.Response(202, text="<!doctype html><title>Making sure you're not a bot!</title>",
                                  headers={"content-type": "text/html; charset=utf-8"})
        q = req.url.params.get("query", "")
        self.queries.append(q)
        rows = []
        if "UNION" in q and "?eproc" in q:  # one record: fields, authors, editors and series in UNION branches
            k = re.search(r"<https://dblp.org/rec/([^>]+)>", q).group(1)
            r = self.records.get(k)
            if r:
                rows = [{"title": r["title"] + ".", "type": BT + r.get("type", "Inproceedings"), "year": r.get("year"),
                         "pages": r.get("pages"), "venue": r.get("venue"), "journal": r.get("journal"),
                         "volume": r.get("volume"), "issue": r.get("issue"),
                         "doi": ("https://doi.org/" + r["doi"]) if r.get("doi") else "", "ee": r.get("ee"),
                         "procTitle": r.get("procTitle"), "procPub": r.get("procPub"), "informal": self._informal(k)}]
                rows += [{"ord": i + 1, "name": n} for i, n in enumerate(r.get("authors", []))]
                rows += [{"eord": i + 1, "ename": n} for i, n in enumerate(r.get("editors", []))]
                st = r.get("series")
                if st:
                    rows += [{"st": "https://dblp.org/streams/" + st["id"], "stitle": st.get("title"), "former": f,
                              "iso": st.get("iso4")} for f in st.get("former") or [""]]
        elif "ql:contains-word" in q:
            words = re.search(r'contains-word "([^"]*)"', q).group(1).split()
            exact = re.search(r'IN \("([^"]*)"', q)
            for k, r in self.records.items():
                toks = _norm(r["title"])
                if exact and r["title"].lower().rstrip(".") != exact.group(1):
                    continue
                if all((any(t.startswith(w[:-1]) for t in toks) if w.endswith("*") else w in toks) for w in words):
                    rows.append({"publ": f"https://dblp.org/rec/{k}", "title": r["title"] + ".",
                                 "type": BT + r.get("type", "Inproceedings"), "year": r.get("year", ""),
                                 "venue": r.get("venue", ""), "informal": self._informal(k)})
        elif "numberOfCreators" in q:  # records by the same authors (names stand in for dblp's person ids)
            k = re.search(r"<https://dblp.org/rec/([^>]+)>", q).group(1)
            base = self.records.get(k, {})
            ours = base.get("authors") or []
            need = 1 if len(ours) < 2 else (2 if len(ours) < 4 else len(ours) - len(ours) // 2)
            for k2, r in self.records.items():
                shared = len(set(r.get("authors") or []) & set(ours))
                if ours and ours[0] in (r.get("authors") or []) and shared >= need and \
                        str(r.get("year", "")) >= str(base.get("year", "")):
                    rows.append({"publ": f"https://dblp.org/rec/{k2}", "title": r["title"] + ".",
                                 "type": BT + r.get("type", "Inproceedings"), "year": r.get("year", ""),
                                 "venue": r.get("venue", ""), "informal": self._informal(k2), "shared": shared})
            rows.sort(key=lambda x: (-x["shared"], x["year"], x["publ"]))
        elif "publishedInStream" in q:  # the record's venue series
            k = re.search(r"<https://dblp.org/rec/([^>]+)>", q).group(1)
            st = self.records.get(k, {}).get("series")
            if st:
                for f in st.get("former") or [""]:
                    rows.append({"st": "https://dblp.org/streams/" + st["id"], "title": st.get("title"),
                                 "former": f, "iso": st.get("iso4")})
        elif "VALUES ?publ" in q and "hasSignature" in q:  # authors of several records
            for k in re.findall(r"<https://dblp.org/rec/([^>]+)>", q):
                for i, n in enumerate(self.records.get(k, {}).get("authors", [])):
                    rows.append({"publ": f"https://dblp.org/rec/{k}", "ord": i + 1, "name": n})
        elif "publishedAsPartOf ?proc . ?proc dblp:hasSignature" in q:  # proceedings editors
            k = re.search(r"<https://dblp.org/rec/([^>]+)>", q).group(1)
            rows = [{"ord": i + 1, "name": n} for i, n in enumerate(self.records.get(k, {}).get("editors", []))]
        elif "VALUES ?doi" in q:
            dois = {d.lower() for d in re.findall(r"<https://doi.org/([^>]+)>", q)}
            rows = [{"publ": f"https://dblp.org/rec/{k}"} for k, r in self.records.items()
                    if r.get("doi", "").lower() in dois]
        elif "hasSignature" in q:
            k = re.search(r"<https://dblp.org/rec/([^>]+)>", q).group(1)
            rows = [{"ord": i + 1, "name": n} for i, n in enumerate(self.records.get(k, {}).get("authors", []))]
        elif "VALUES ?publ" in q:
            k = re.search(r"<https://dblp.org/rec/([^>]+)>", q).group(1)
            r = self.records.get(k)
            if r:
                rows = [{"title": r["title"] + ".", "type": BT + r.get("type", "Inproceedings"), "year": r.get("year"),
                         "pages": r.get("pages"), "venue": r.get("venue"), "journal": r.get("journal"),
                         "volume": r.get("volume"), "issue": r.get("issue"),
                         "doi": ("https://doi.org/" + r["doi"]) if r.get("doi") else "", "ee": r.get("ee"),
                         "procTitle": r.get("procTitle"), "procPub": r.get("procPub"), "informal": self._informal(k)}]
        return httpx.Response(200, json=_bindings(rows), headers={"content-type": "application/sparql-results+json"})


def client(fake: FakeDblp | None = None, routes: dict | None = None, log: list | None = None) -> httpx.AsyncClient:
    """dblp SPARQL goes to `fake`; other URLs match `routes` by substring (value: body or (status, body))."""
    def handler(req: httpx.Request):
        url = str(req.url)
        if log is not None:
            log.append(url)
        if url.startswith("https://sparql.dblp.org/") and fake is not None:
            return fake.response(req)
        for k, v in (routes or {}).items():
            if k in url:
                status, body = v if isinstance(v, tuple) else (200, v)
                if isinstance(body, (dict, list)):
                    return httpx.Response(status, json=body)
                if isinstance(body, bytes):
                    return httpx.Response(status, content=body)
                return httpx.Response(status, text=body)
        return httpx.Response(404, text="not found")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def replay(name: str = "bib_live.json", overrides: dict | None = None, log: list | None = None) -> httpx.AsyncClient:
    """Serve responses recorded from the real services (exact URL match). `log` collects the URLs asked."""
    recorded = {x["url"]: x for x in json.loads((FIXTURES / name).read_text(encoding="utf-8"))}

    def handler(req: httpx.Request):
        url = str(req.url)
        if log is not None:
            log.append(url)
        for k, v in (overrides or {}).items():
            if k in url:
                return v(req) if callable(v) else v
        x = recorded.get(url)
        if not x:
            return httpx.Response(599, text=f"no recording for {url}")
        return httpx.Response(x["status"], text=x["body"], headers={"content-type": x["content_type"]})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))

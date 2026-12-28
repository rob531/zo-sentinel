"""/mcp search_servers: a domain or URL finds the listings served from that address."""
import re

import pytest

from app import identity
from app import mcp_endpoint as M
from app import public_pages as P

ROWS = [
    ("n1", "someone/example.law-notes", "github", "https://github.com/someone/example.law-notes", "LOW"),
    ("h1", "Example (hosted)", "curated_hosted", "https://mcp.example.law/anthropic", "HIGH"),
    ("x1", "Other", "curated_hosted", "https://mcp.notexample.law/a", "LOW"),
    ("x2", "Lookalike", "curated_hosted", "https://example.law.other.com/a", "LOW"),
    ("g1", "acme/tool", "github", "https://github.com/acme/tool", None),
    ("g2", "acme/tool-extra", "github", "https://github.com/acme/tool-extra", "LOW"),
]


class _DB:
    """Answers the endpoint's statements from ROWS."""
    bind = None
    statements: list = []
    fail_host_scan = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, stmt, params):
        sql = str(stmt)
        _DB.statements.append(sql)
        if "url IN" in sql:
            hits = [r for r in ROWS if r[3] in params["same"]]
        elif "url ~*" in sql:
            if _DB.fail_host_scan:
                raise RuntimeError("statement timeout")
            hits = [r for r in ROWS if re.search(params["p"], r[3], re.I)]
        else:
            frag = params["l"].strip("%").replace("\\", "").lower()
            hits = [r for r in ROWS if frag in r[1].lower() or r[3] == params.get("u")]
            if "upper(risk_tier)" in sql:
                hits = [r for r in hits if r[4]]

        class R:
            def all(self):
                return hits
        return R()


@pytest.fixture(autouse=True)
def _fake(monkeypatch):
    monkeypatch.setattr(P, "_session", _DB)
    monkeypatch.setattr(M, "_SEARCH_CACHE", M._TTLCache())
    monkeypatch.setattr(identity, "canonical_map", lambda db, ids: {i: i for i in ids})
    monkeypatch.setattr(_DB, "statements", [])
    monkeypatch.setattr(_DB, "fail_host_scan", False)


def _ids(q):
    r = M.call_tool("search_servers", {"query": q, "limit": 10})
    return [i["server_id"] for i in r["structuredContent"]["results"]]


@pytest.mark.parametrize("q", ["example.law", "Example.LAW", "www.example.law", "https://example.law/",
                               "mcp.example.law", "mcp.example.law/anthropic"])
def test_address_finds_its_listing_first(q):
    assert _ids(q)[0] == "h1"


def test_lookalike_hosts_are_not_matched():
    assert _ids("example.law") == ["h1", "n1"]


@pytest.mark.parametrize("q", ["github.com/acme/tool", "https://github.com/acme/tool.git", "http://github.com/acme/tool/"])
def test_repository_address_uses_the_index_only(q):
    assert _ids(q) == ["g1"]
    assert not any("url ~*" in s for s in _DB.statements)


@pytest.mark.parametrize("q", ["filesystem", "acme/tool", "example law", "v1.2"])
def test_name_searches_do_not_read_addresses(q):
    assert M.url_query(q) is None
    _ids(q)
    assert not any("url ~*" in s or "url IN" in s for s in _DB.statements)


def test_slow_address_search_keeps_the_name_results(monkeypatch):
    monkeypatch.setattr(_DB, "fail_host_scan", True)
    assert _ids("example.law") == ["n1"]


def test_address_match_survives_the_switch_to_the_main_listing(monkeypatch):
    # h1 is another listing of g1: g1 is shown, still ahead of the rated name match.
    monkeypatch.setattr(identity, "canonical_map", lambda db, ids: {i: "g1" if i == "h1" else i for i in ids})
    monkeypatch.setattr(M, "collapse_to_identity",
                        lambda db, c, q=None: [ROWS[4] if r[0] == "h1" else r for r in c])
    assert _ids("example.law") == ["g1", "n1"]

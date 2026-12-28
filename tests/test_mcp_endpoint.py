"""AssayMark public MCP endpoint: protocol shape and disclaimer rules."""
from datetime import datetime, timezone

import pytest

from app import mcp_endpoint as M


def test_initialize_and_list():
    r = M.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t"}}})
    assert r["result"]["protocolVersion"] == "2025-03-26"
    assert "tools" in r["result"]["capabilities"]
    assert "automated heuristic estimations" in r["result"]["instructions"]
    assert M.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    names = {t["name"] for t in M.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
    assert names == {"search_servers", "get_assessment"}


def test_errors():
    assert M.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})["error"]["code"] == -32601
    assert M.handle({"id": 4})["error"]["code"] == -32600
    r = M.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "drop"}})
    assert r["error"]["code"] == -32602


def _view(**kw):
    v = {"server_id": "abc", "name": "demo", "url": None, "source": "github", "description": "",
         "status": "scored", "tier": "HIGH", "evidence": 0.61, "axes": {"overall_risk": "HIGH",
         "maintainer_trust": "UNKNOWN_AUTHOR"}, "scored_at": datetime.now(timezone.utc),
         "model_version": "v5", "trusted_cap": False, "held_back": False}
    v.update(kw)
    return v


def test_payload_carries_disclaimer_and_dispute():
    for v in (_view(), _view(held_back=True), _view(status="unassessed", tier=None, axes={})):
        p = M.assessment_payload(v)
        assert "automated heuristic estimations" in p["disclaimer"]
        assert p["dispute"].endswith("/dispute?server_id=abc")
        assert "automated heuristic estimations" in M._assessment_text(p)


def test_held_back_has_no_tier():
    p = M.assessment_payload(_view(held_back=True))
    assert p["status"] == "under_recalibration" and p["tier"] is None and p["axes"] == {}


def test_neutral_labels():
    p = M.assessment_payload(_view())
    assert p["axes"]["Maintainer record"] == "No public track record found"


def test_http_route():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 200 and r.json()["result"]["tools"]
    assert c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    assert c.post("/mcp", content=b"{bad").status_code == 400
    assert c.get("/mcp").status_code == 405


def test_fu1651_hybrid_payload_discloses_method():
    p = M.assessment_payload(_view(hybrid=True, tier="HIGH", model_version="v6c_x402_hybrid"))
    assert p["status"] == "assessed" and p["scoring_method"] == "hybrid_model_plus_review"
    assert "hybrid model-plus-review" in p["note"] and p["disclaimer"]


def test_search_ranks_assessed_servers_first():
    # 2026-12-09: lookups returned five Unassayed rows while assessed namesakes existed.
    cands = [("a", "x-notion", "github", "u1", None),
             ("b", "notion-mcp", "github", "u2", "unassessed"),
             ("c", "notion", "github", "u3", "MEDIUM"),
             ("d", "notion2", "github", "u4", "LOW"),
             ("e", "notion3", "github", "https://exact", None)]
    out = M.rank_search_rows(cands, "https://exact")
    assert [r[0] for r in out] == ["e", "c", "d", "a", "b"]
    assert all(len(r) == 4 for r in out)
    assert [r[0] for r in M.rank_search_rows(cands, "notion")][:2] == ["c", "d"]


def test_search_dedupes_scored_prefetch_and_falls_back(monkeypatch):
    cands = [("c", "notion", "github", "u3", "MEDIUM"),
             ("a", "x-notion", "github", "u1", None),
             ("c", "notion", "github", "u3", "MEDIUM")]
    assert [r[0] for r in M.rank_search_rows(cands, "notion")] == ["c", "a"]

    class Boom:
        def __enter__(self): raise RuntimeError("statement timeout")
        def __exit__(self, *a): return False
    monkeypatch.setattr(M.P, "_session", lambda: Boom())
    assert M._scored_candidates("%notion%", 5) == []


# --- 2026-12-23: lookups by our own scheduled checks are not take-up.
def test_call_source_and_own_calls_counted_apart(monkeypatch):
    from app import mcp_endpoint as M
    from app import traffic as T

    class R:
        def __init__(self, **h):
            self.headers = h
    assert M.call_source(R(**{"user-agent": "registry-tier-drift-guard/1"})) == "own"
    assert M.call_source(R(**{"user-agent": "Mozilla/5.0", "origin": "https://x-y.static.hf.space"})) == "space"
    assert M.call_source(R(**{"user-agent": "Mozilla/5.0", "origin": "https://example.org"})) == "browser"
    assert M.call_source(R(**{"user-agent": "claude-code/2.0"})) == "client"
    assert M.call_source(R(**{"user-agent": "assaymark-space/1 python-requests/2.32"})) == "space"

    seen = []
    monkeypatch.setattr(T.COUNTER, "record_mcp", lambda k, n: seen.append((k, n)) or True)
    monkeypatch.setattr(M, "call_tool", lambda name, args: M._tool_text("ok"))
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search_servers", "arguments": {"query": "x"}}}
    init = {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"clientInfo": {"name": "guard"}}}
    M.handle(call, "own"); M.handle(init, "own")
    assert seen == [("own", "search_servers")]
    seen.clear()
    M.handle(call, "space"); M.handle(init); M.handle(call)
    assert seen == [("tool", "search_servers"), ("src", "space"), ("client", "guard"),
                    ("tool", "search_servers"), ("src", "client")]

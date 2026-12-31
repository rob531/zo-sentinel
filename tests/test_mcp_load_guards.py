"""/mcp load guards: the production DB is small, so lookups must not be able to swamp it."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import mcp_endpoint as M
from app import public_pages as P


class _FakeDB:
    calls = 0

    def __init__(self):
        self.bind = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, *a, **k):
        _FakeDB.calls += 1

        class R:
            def all(self_inner):
                return []
        return R()


def _search(q):
    return M.call_tool("search_servers", {"query": q})


def test_repeat_and_no_match_searches_are_cached(monkeypatch):
    monkeypatch.setattr(P, "_session", _FakeDB)
    monkeypatch.setattr(M, "_SEARCH_CACHE", M._TTLCache())
    _FakeDB.calls = 0
    for _ in range(5):
        r = _search("qqxqjz-nothing")
        assert r["structuredContent"] == {"results": []}
    _search("QQXQJZ-nothing")              # case-insensitive key
    # One uncached search = the whole-name query, the scored-first query and the plain scan; the
    # four repeats and the case variant hit the cache.
    assert _FakeDB.calls == 3


def test_busy_when_no_search_slot(monkeypatch):
    import threading
    monkeypatch.setattr(P, "_session", _FakeDB)
    monkeypatch.setattr(M, "_SEARCH_CACHE", M._TTLCache())
    sem = threading.BoundedSemaphore(1)
    sem.acquire()
    monkeypatch.setattr(M, "_SEARCH_SLOTS", sem)
    _FakeDB.calls = 0
    r = _search("anything")
    assert r["isError"] and "busy" in r["content"][0]["text"]
    assert _FakeDB.calls == 0


def _client():
    app = FastAPI()
    app.include_router(M.router)
    return TestClient(app)


def _call(i):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call",
            "params": {"name": "get_assessment", "arguments": {"server_id": "!bad"}}}


def test_batch_tool_calls_capped(monkeypatch):
    monkeypatch.setattr(P, "LIMITER", P._RateLimiter())
    r = _client().post("/mcp", json=[_call(i) for i in range(M.MAX_BATCH_CALLS + 1)])
    assert r.status_code == 400


def test_batch_calls_spend_rate_limit(monkeypatch):
    monkeypatch.setattr(P, "LIMITER", P._RateLimiter(limit=6, window=60))
    c = _client()
    assert c.post("/mcp", json=[_call(i) for i in range(5)]).status_code == 200   # 5 slots
    assert c.post("/mcp", json=_call(9)).status_code == 200                       # 6th
    assert c.post("/mcp", json=_call(10)).status_code == 429                      # over

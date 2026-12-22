"""/servers/search must answer the same request the same way every time (r11-31).

Live 2026-12-22: the same /servers/search?q=postgres&limit=10 sent three times returned
1/10 then 0/10 shared servers, because the limited query had no ORDER BY and Postgres
returned whichever matching rows its scan reached first. The fix orders the limited read
by the primary key, so the shortlist is total and repeatable.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_registry_search_api as sapi
from app.db import get_session
from app.models import Base, McpServerRegistry

# Inserted out of key order: sqlite's unordered scan returns insertion (rowid) order,
# so an unordered LIMIT 2 answers [m, z] and an ordered one answers [a, b].
ROWS = [("m", "pg one"), ("z", "pg two"), ("a", "pg three"), ("b", "pg four"),
        ("q", "other")]


@pytest.fixture()
def env():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=i, name=n, registry_source="npm")
                   for i, n in ROWS])
        s.commit()
    seen = []

    @event.listens_for(eng, "before_cursor_execute")
    def _log(conn, cursor, statement, params, context, executemany):
        seen.append(statement)

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app), seen


def _ids(resp):
    assert resp.status_code == 200, resp.text
    return [r["server_id"] for r in resp.json()["results"]]


def _search_sql(seen):
    # Two limited reads since r11-35 (assessed first, then the rest); each must be
    # ordered by the primary key. Returns them joined so a check covers both.
    sel = [s for s in seen if "FROM mcp_server_registry" in s and "LIMIT" in s.upper()]
    assert len(sel) == 2, sel
    return [" ".join(x.split()).lower() for x in sel]


@pytest.mark.parametrize("params", [
    {"q": "pg"}, {}, {"q": "pg", "registry_source": "npm"}, {"name": "pg"},
    {"q": "pg", "risk_tier": "LOW"}])
def test_limited_search_sql_is_ordered_by_primary_key(env, params):
    c, seen = env
    _ids(c.get("/servers/search", params=dict(params, limit=2)))
    for sql in _search_sql(seen):
        assert "order by mcp_server_registry.server_id" in sql
        assert sql.index("order by") < sql.index("limit")


def test_limit_takes_the_lowest_keys_not_scan_order(env):
    c, _ = env
    assert _ids(c.get("/servers/search", params={"q": "pg", "limit": 2})) == ["a", "b"]
    assert _ids(c.get("/servers/search", params={"q": "pg"})) == ["a", "b", "m", "z"]


def test_the_same_search_answers_identically(env):
    c, _ = env
    first = _ids(c.get("/servers/search", params={"q": "pg", "limit": 3}))
    assert all(_ids(c.get("/servers/search", params={"q": "pg", "limit": 3})) == first
               for _ in range(5))

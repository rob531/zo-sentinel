"""A tier that flips between the two reads of one page must not cut the walk (r11-45).

Argon QA-20261222T192743Z-16736 (v1): limit=2, rows k01 HIGH, k03 HIGH, k04/k05 NULL.
The assessed read returns [k01, k03]; k03 flips to NULL before the unassessed read,
which then spent its one slot on k03, deduped it after LIMIT, looked exhausted, and
returned next_cursor=None -- k04 and k05 were never reachable.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_registry_search_api as sapi
from app.db import get_session
from app.models import Base, McpServerRegistry


@pytest.fixture()
def flip_client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=i, name=f"pg {i}", risk_tier=t)
                   for i, t in [("k01", "HIGH"), ("k03", "HIGH"),
                                ("k04", None), ("k05", None)]])
        s.commit()
    state = {"reads": 0}

    @event.listens_for(eng, "before_cursor_execute")
    def _flip(conn, cursor, statement, params, context, executemany):
        # Just before the second registry read of the request (the first is fully
        # fetched by then), demote k03 -- a concurrent backfill.
        if "FROM mcp_server_registry" in statement and "LIMIT" in statement.upper():
            state["reads"] += 1
            if state["reads"] == 2:
                cursor.connection.execute(
                    "UPDATE mcp_server_registry SET risk_tier = NULL WHERE server_id = 'k03'")

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app)


def test_flip_between_reads_keeps_a_next_cursor(flip_client):
    body = flip_client.get("/servers/search", params={"q": "pg", "limit": 2}).json()
    assert [x["server_id"] for x in body["results"]] == ["k01", "k03"]
    assert body["next_cursor"] is not None, body
    nxt = flip_client.get("/servers/search", params={"q": "pg", "limit": 2,
                                                      "after": body["next_cursor"]}).json()
    assert [x["server_id"] for x in nxt["results"]] == ["k04", "k05"]


def test_overlong_cursor_is_400(flip_client):
    r = flip_client.get("/servers/search", params={"q": "pg", "after": "a:" + "x" * 600})
    assert r.status_code == 400

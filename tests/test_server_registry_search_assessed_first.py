"""/servers/search shows assessed servers before unassessed ones (r11-35).

Prod 2026-12-22, read-only: ordered by server_id alone, q=slack's top 10 held 5
unassessed rows although 725 of its 1107 matches carry a verdict; q=mcp 4/10 with
310,650 assessed. Assessed (a tier in served_tier.TIERS, case/space-insensitive)
rows now rank first, server_id breaks ties, so the order stays total.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_registry_search_api as sapi
from app.db import get_session
from app.models import Base, McpServerRegistry

# Inserted OUT of key order (sqlite's unordered scan returns insertion order), and the
# lowest keys are not verdicts: key order alone, or scan order, fills the page wrongly.
ROWS = [("z", "pg z", "CRITICAL"), ("e", "pg e", "unknown"), ("x", "pg x", "HIGH"),
        ("a", "pg a", None), ("y", "pg y", " low "), ("d", "pg d", "   "),
        ("b", "pg b", "unassessed"), ("c", "pg c", "pending"),
        ("g", "pg g", "unassessed"), ("f", "pg f", "unassessed"), ("q", "other", "LOW")]
ASSESSED = ["x", "y", "z"]
UNASSESSED = ["a", "b", "c", "d", "e", "f", "g"]


@pytest.fixture()
def client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=i, name=n, registry_source="npm",
                                     risk_tier=t) for i, n, t in ROWS])
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app)


def _ids(resp):
    assert resp.status_code == 200, resp.text
    return [r["server_id"] for r in resp.json()["results"]]


def test_page_shows_assessed_before_unassessed(client):
    assert _ids(client.get("/servers/search", params={"q": "pg", "limit": 3})) == ASSESSED


def test_full_order_is_assessed_then_unassessed_each_by_key(client):
    assert _ids(client.get("/servers/search", params={"q": "pg"})) == ASSESSED + UNASSESSED


def test_page_boundary_inside_the_unassessed_tail(client):
    # limit 5 = all 3 assessed + the 2 lowest-keyed unassessed.
    assert _ids(client.get("/servers/search", params={"q": "pg", "limit": 5})) == [
        "x", "y", "z", "a", "b"]


def test_sentinel_blank_and_padded_unassessed_never_rank_as_verdicts(client):
    first = _ids(client.get("/servers/search", params={"q": "pg", "limit": 3}))
    assert not {"c", "d", "e"} & set(first)


def test_all_unassessed_falls_back_to_key_order(client):
    # Three literal "unassessed" rows inserted b, g, f: key order is b, f, g.
    assert _ids(client.get("/servers/search", params={"q": "pg", "limit": 3,
                                                      "risk_tier": "unassessed"})) == ["b", "f", "g"]


def test_order_is_repeatable(client):
    first = _ids(client.get("/servers/search", params={"q": "pg", "limit": 4}))
    assert first == ["x", "y", "z", "a"]
    assert all(_ids(client.get("/servers/search", params={"q": "pg", "limit": 4})) == first
               for _ in range(5))



@pytest.fixture()
def client_sql():
    from sqlalchemy import event
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=i, name=n, registry_source="npm",
                                     risk_tier=t) for i, n, t in ROWS])
        s.commit()
    seen = []

    @event.listens_for(eng, "before_cursor_execute")
    def _log(conn, cursor, statement, params, context, executemany):
        if "FROM mcp_server_registry" in statement and "LIMIT" in statement.upper():
            seen.append(" ".join(statement.split()).lower())

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app), seen


@pytest.mark.parametrize("tier,want", [("unassessed", ["b", "f", "g"]), ("HIGH", ["x"]),
                                       ("pending", ["c"])])
def test_tier_filter_folds_the_bucket_to_a_constant(client_sql, tier, want):
    # Prod 2026-12-22: risk_tier=unassessed made the "assessed" read walk all 665k
    # keys to return 0 rows (1.7s vs 0.3ms). With the filter set, each row's bucket
    # is known, so neither read may test the column with upper(trim(...)).
    c, seen = client_sql
    assert _ids(c.get("/servers/search", params={"risk_tier": tier, "limit": 5})) == want
    assert len(seen) == 2 and not any("upper(trim(" in s for s in seen), seen


def test_unfiltered_search_does_test_the_column(client_sql):
    # limit spans both buckets, so both reads run and each tests the column.
    c, seen = client_sql
    _ids(c.get("/servers/search", params={"q": "pg", "limit": 50}))
    assert len(seen) == 2 and all("upper(trim(" in s for s in seen), seen


def test_page_the_assessed_read_fills_skips_the_second_read(client_sql):
    # r11-45: when the assessed read returns limit+1 rows the page is full and has a
    # next_cursor, so the unassessed read is not issued (it used to run with LIMIT 0).
    c, seen = client_sql
    r = c.get("/servers/search", params={"q": "pg", "limit": 1})
    assert r.json()["next_cursor"] and len(seen) == 1, seen

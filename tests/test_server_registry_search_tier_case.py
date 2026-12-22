"""?risk_tier= accepts the tier however it is cased or padded (r11-41).

Prod 2026-12-22, read-only: /servers/search?q=slack&risk_tier=HIGH returned 100 rows,
risk_tier=high / Critical / " HIGH" returned 200 with 0 rows -- a lowercase lookup read
as "no risky servers". The published spellings (HIGH, unassessed) are canonicalised;
any other value still matches the stored text exactly.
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

ROWS = [("a", "pg a", "HIGH"), ("b", "pg b", "CRITICAL"), ("c", "pg c", "unassessed"),
        ("d", "pg d", "pending"), ("e", "pg e", "LOW")]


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


@pytest.mark.parametrize("typed,want", [
    ("HIGH", ["a"]), ("high", ["a"]), ("High", ["a"]), (" HIGH", ["a"]), ("high ", ["a"]),
    ("critical", ["b"]), ("Critical", ["b"]), ("low", ["e"]),
    ("unassessed", ["c"]), ("UNASSESSED", ["c"]), (" Unassessed ", ["c"]),
])
def test_tier_filter_ignores_case_and_padding(client, typed, want):
    assert _ids(client.get("/servers/search", params={"q": "pg", "risk_tier": typed})) == want


def test_filtered_rows_print_the_canonical_tier(client):
    r = client.get("/servers/search", params={"q": "pg", "risk_tier": "critical"})
    assert [x["risk_tier"] for x in r.json()["results"]] == ["CRITICAL"]


@pytest.mark.parametrize("typed,want", [("pending", ["d"]), ("Pending", []), ("bogus", [])])
def test_other_values_still_match_the_stored_text_exactly(client, typed, want):
    assert _ids(client.get("/servers/search", params={"q": "pg", "risk_tier": typed})) == want


def test_canonical_tier_unit():
    f = sapi._canonical_tier
    assert f(None) is None
    assert f("medium") == "MEDIUM" and f("\tLow\n") == "LOW"
    assert f("UnAssessed") == "unassessed"
    assert f("pending") == "pending" and f("") == ""

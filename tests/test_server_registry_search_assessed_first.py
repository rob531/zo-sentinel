"""/servers/search shows assessed servers before unassessed ones (r11-35).

Prod 2026-12-22, read-only: ordered by server_id alone, q=slack's top 10 held 5
unassessed rows although 725 of its 1107 matches carry a verdict; q=mcp 4/10 with
310,650 assessed matches. A risk lookup whose first page has no risk verdict while
hundreds exist is the wrong answer. Assessed rows now rank first, server_id breaks
ties, so the order stays total and repeatable.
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

# Lowest keys are unassessed, so key order alone would fill the page with them.
ROWS = [("a", "pg a", None), ("b", "pg b", "unassessed"), ("c", "pg c", "UNASSESSED"),
        ("d", "pg d", ""), ("e", "pg e", "unknown"), ("x", "pg x", "HIGH"),
        ("y", "pg y", "LOW"), ("z", "pg z", "CRITICAL"), ("q", "other", "LOW")]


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
    assert _ids(client.get("/servers/search", params={"q": "pg", "limit": 3})) == ["x", "y", "z"]


def test_unassessed_follow_in_key_order(client):
    assert _ids(client.get("/servers/search", params={"q": "pg"})) == [
        "x", "y", "z", "a", "b", "c", "d", "e"]


def test_all_unassessed_falls_back_to_key_order(client):
    assert _ids(client.get("/servers/search", params={"q": "pg", "limit": 2,
                                                      "risk_tier": "unassessed"})) == ["b"]


def test_order_is_repeatable(client):
    first = _ids(client.get("/servers/search", params={"q": "pg", "limit": 4}))
    assert first == ["x", "y", "z", "a"]
    assert all(_ids(client.get("/servers/search", params={"q": "pg", "limit": 4})) == first
               for _ in range(5))

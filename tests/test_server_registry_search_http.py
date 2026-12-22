"""GET /servers/search over HTTP, so the response model is actually exercised.

The endpoint returned 500 on the live site for any search that matched an assessed
server: last_assessed is a datetime column but the response model declared it str
(and declared nullable columns non-null). Tests that call the handler directly skip
response validation, so they stayed green.
"""
import os
from datetime import datetime, timezone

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


@pytest.fixture()
def client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([
            McpServerRegistry(server_id="assessed", name="github tools", url="https://e.com/a",
                              registry_source="npm", risk_tier="LOW",
                              last_assessed=datetime(2026, 12, 3, tzinfo=timezone.utc)),
            McpServerRegistry(server_id="sparse", name="github sparse"),
            McpServerRegistry(server_id="nameless"),
            McpServerRegistry(server_id="other", name="weather", url="https://e.com/w",
                              registry_source="npm", risk_tier="LOW"),
            McpServerRegistry(server_id="pay", name="x402 payments", url="https://e.com/p",
                              registry_source="npm", risk_tier="HIGH"),
        ])
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app, raise_server_exceptions=False)


def _ids(resp):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["count"] == len(body["results"])
    return {r["server_id"] for r in body["results"]}


@pytest.mark.parametrize("param", ["q", "name"])
def test_search_filters_and_serialises_assessed_and_sparse_rows(client, param):
    r = client.get("/servers/search", params={param: "github"})
    assert _ids(r) == {"assessed", "sparse"}
    rows = {x["server_id"]: x for x in r.json()["results"]}
    assert rows["assessed"]["last_assessed"].startswith("2026-12-03T00:00:00")
    assert rows["sparse"]["url"] is None


def test_unfiltered_search_serves_rows_with_null_columns(client):
    assert "nameless" in _ids(client.get("/servers/search"))


def test_limit_is_clamped(client):
    assert len(_ids(client.get("/servers/search", params={"limit": -1}))) == 1
    assert len(_ids(client.get("/servers/search", params={"limit": 10**9}))) == 5


def test_tier_under_recalibration_is_not_exposed(client):
    r = client.get("/servers/search", params={"q": "x402"})
    assert _ids(r) == {"pay"}
    assert r.json()["results"][0]["risk_tier"] is None
    assert _ids(client.get("/servers/search", params={"risk_tier": "HIGH"})) == set()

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
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity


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
            # Scored by the x402 hybrid (LOW) after an older served model (HIGH).
            McpServerRegistry(server_id="hybrid", name="x402 rescored", url="https://e.com/h",
                              registry_source="npm", risk_tier="HIGH"),
        ])
        for i, (sid, mv, label, day) in enumerate([
                ("pay", "v5", "HIGH", 1),
                ("hybrid", "v5", "HIGH", 1),
                ("hybrid", "v6c_x402_hybrid", "LOW", 2)], start=1):
            s.add(McpLlmAxisScore(id=i, server_id=sid, model_version=mv,
                                  axis_name="overall_risk", label=label,
                                  scored_at=datetime(2026, 12, day)))
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    c = TestClient(app, raise_server_exceptions=False)

    def add(*rows):
        with TS() as s:
            s.add_all(rows)
            s.commit()

    c.add = add
    return c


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
    assert len(_ids(client.get("/servers/search", params={"limit": 10**9}))) == 6


def _tiers(client, **params):
    r = client.get("/servers/search", params=params)
    _ids(r)
    return {x["server_id"]: x["risk_tier"] for x in r.json()["results"]}


def test_hybrid_off_the_allowlist_keeps_every_payments_tier_hidden(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5")
    assert _tiers(client, q="x402") == {"pay": None, "hybrid": None}
    assert _tiers(client, risk_tier="HIGH") == {}


def test_hybrid_on_the_allowlist_shows_its_published_tier_only(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5,v6c_x402_hybrid")
    # The hybrid's own tier, not the stale HIGH in the registry; "pay" stays hidden.
    assert _tiers(client, q="x402") == {"pay": None, "hybrid": "LOW"}
    assert _tiers(client, risk_tier="HIGH") == {}


def test_alias_listing_shows_its_canonical_servers_tier(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5,v6c_x402_hybrid")
    # Old scores of their own, but each page shows the canonical listing's assessment.
    client.add(
        McpServerRegistry(server_id="alias", name="solx402 alias", risk_tier="CRITICAL"),
        McpServerRegistry(server_id="alias-hidden", name="solpay alias", risk_tier="HIGH"),
        ServerIdentity(server_id="alias", canonical_server_id="hybrid", identity_key="k1",
                       base_key="k1", identity_class="repo", rule="test"),
        ServerIdentity(server_id="alias-hidden", canonical_server_id="pay", identity_key="k2",
                       base_key="k2", identity_class="repo", rule="test"),
    )
    assert _tiers(client, q="alias") == {"alias": "LOW", "alias-hidden": None}
    assert _tiers(client, q="alias", risk_tier="HIGH") == {}

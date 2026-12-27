"""GET /api/watchlist serves each watched listing's tier as the public page does (r11-254).

POST /api/watchlist accepts ANY server_id, and /auth/register is open signup, so the list read was
an oracle on the raw mcp_server_registry row: an alias listing served its own stale tier instead of
its canonical's, and a held-back (agent-payments) pool listing served the stale pre-recalibration
tier the public page withholds. Same rule as GET /servers/{id}/verdict (r11-250, #19579).

Pole A (fix): alias -> canonical's tier (listing keeps its own name); hidden pool listing -> tier
withheld; pool alias of a non-pool canonical stays withheld; plain and missing listings unchanged;
IDENTITY_RESOLVE=0 restores the per-listing tier. Pole B (origin/main): alias serves 'unassessed',
pool serves HIGH -> RED.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, ServerIdentity
from clerk_m2m_auth import Principal, get_principal

import verdict_watchlist_service as W

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Pay per tool call, non-custodial settlement."
CANON, ALIAS, POOL, POOL_ALIAS, SOLO = "a_canon", "b_alias", "c_pool", "d_pool_alias", "e_solo"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    for sid, desc, tier in ((CANON, PLAIN, "CRITICAL"), (ALIAS, PLAIN, "unassessed"), (POOL, PAY, "HIGH"),
                            (POOL_ALIAS, PAY, "HIGH"), (SOLO, PLAIN, "LOW")):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=tier, scan_count=1))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (POOL_ALIAS, CANON)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged", canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    app.include_router(W.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u1", role="user")
    c = TestClient(app)
    for sid in (ALIAS, POOL, POOL_ALIAS, SOLO, "nope"):
        assert c.post("/api/watchlist", json={"server_id": sid}).status_code == 201
    return c


def _items(client):
    return {i["server_id"]: i for i in client.get("/api/watchlist").json()["items"]}


def test_alias_serves_canonical_tier(client):
    i = _items(client)[ALIAS]
    assert i["risk_tier"] == "CRITICAL" and i["canonical_server_id"] == CANON
    assert i["server_name"] == ALIAS and i["tier_withheld"] is False


def test_hidden_pool_listing_tier_withheld(client):
    i = _items(client)[POOL]
    assert i["risk_tier"] is None and i["tier_withheld"] is True


def test_pool_alias_of_plain_canonical_stays_withheld(client):
    i = _items(client)[POOL_ALIAS]
    assert i["risk_tier"] is None and i["tier_withheld"] is True and i["canonical_server_id"] is None


def test_plain_and_missing_unchanged(client):
    it = _items(client)
    assert it[SOLO]["risk_tier"] == "LOW" and it[SOLO]["tier_withheld"] is False
    assert it[SOLO]["canonical_server_id"] is None
    assert it["nope"]["risk_tier"] == "unknown" and it["nope"]["server_name"] == "nope"


def test_kill_switch_restores_per_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    it = _items(client)
    assert it[ALIAS]["risk_tier"] == "unassessed"
    assert it[POOL]["risk_tier"] is None and it[POOL]["tier_withheld"] is True


def test_failed_pool_read_withholds(client, monkeypatch):
    import app.rating_view as RV

    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    it = _items(client)
    assert all(it[s]["risk_tier"] is None and it[s]["tier_withheld"] for s in (ALIAS, POOL, SOLO))
    assert it[ALIAS]["canonical_server_id"] is None

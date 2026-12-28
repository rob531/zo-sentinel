"""/servers/{id}/verdict and /servers/verdicts answer per server, never a hidden pool label (r11-250).

Both routes need only a bearer token, and /auth/register is open signup. They served the raw
mcp_server_registry row: on prod 2026-12-26 (read-only, main 464a5306 in-process) 138/200 alias
listings served their own stale tier (64 lower than a HIGH/CRITICAL canonical), 27/300 hidden
held-back pool listings served a stale tier (18 HIGH/CRITICAL), and 270/2500 list rows were alias
listings.

Pole A (fix): an alias answers with its canonical (pool_safe_canonical, as /verdict_summary); a
hidden pool listing serves no labels; a pool alias of a non-pool canonical stays withheld; the list
holds one row per server, alias listings excluded before LIMIT; IDENTITY_RESOLVE=0 restores the
per-listing behaviour. Pole B (origin/main): alias serves its own UNASSESSED, pool serves HIGH,
the list holds the alias rows -> RED.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, ServerIdentity
from app.security import get_principal

import server_verdict_router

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
    for sid, desc, tier, verdict in ((CANON, PLAIN, "CRITICAL", "DANGER"), (ALIAS, PLAIN, "unassessed", None),
                                     (POOL, PAY, "HIGH", "RISKY"), (POOL_ALIAS, PAY, "HIGH", "RISKY"),
                                     (SOLO, PLAIN, "LOW", "SAFE")):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=tier, verdict=verdict,
                                 verdict_reasoning="r", confidence=0.9, trust_score=0.5, scan_count=1))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (POOL_ALIAS, CANON)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged", canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    app.include_router(server_verdict_router.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: None
    return TestClient(app)


def test_alias_answers_with_canonical(client):
    j = client.get(f"/servers/{ALIAS}/verdict").json()
    assert j["risk_tier"] == "CRITICAL" and j["verdict"] == "DANGER"
    assert j["server_id"] == CANON and j["requested_server_id"] == ALIAS


def test_hidden_pool_listing_serves_no_labels(client):
    j = client.get(f"/servers/{POOL}/verdict").json()
    assert j["tier_withheld"] is True
    assert j["risk_tier"] is None and j["verdict"] is None and j["confidence"] is None
    assert j["trust_score"] is None and j["verdict_reasoning"] is None


def test_pool_alias_of_plain_canonical_stays_withheld(client):
    j = client.get(f"/servers/{POOL_ALIAS}/verdict").json()
    assert j["server_id"] == POOL_ALIAS and j["risk_tier"] is None and j["tier_withheld"] is True


def test_plain_listing_unchanged(client):
    j = client.get(f"/servers/{SOLO}/verdict").json()
    assert j["risk_tier"] == "LOW" and j["verdict"] == "SAFE" and j["tier_withheld"] is False
    assert j["requested_server_id"] is None
    assert client.get("/servers/nope/verdict").status_code == 404


def test_list_one_row_per_server_pool_masked(client):
    rows = client.get("/servers/verdicts").json()
    ids = [r["server_id"] for r in rows]
    assert ids == [CANON, POOL, SOLO]
    pool = rows[1]
    assert pool["risk_tier"] is None and pool["tier_withheld"] is True
    # Offset counts servers: page 2 of size 1 is the pool server, not an alias listing.
    assert [r["server_id"] for r in client.get("/servers/verdicts?limit=1&offset=1").json()] == [POOL]


def test_kill_switch_restores_per_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert client.get(f"/servers/{ALIAS}/verdict").json()["risk_tier"] == "unassessed"
    assert len(client.get("/servers/verdicts").json()) == 5

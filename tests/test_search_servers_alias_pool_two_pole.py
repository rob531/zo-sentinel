"""GET /search/servers serves the tier a server's page shows, never a hidden one (r11-298).

The org-entity search returned raw mcp_server_registry rows: every alias listing
(server_identity canonical <> self) carried its own stored risk_tier/verdict, though its page shows
the canonical's assessment, and held-back (agent-payments) pool listings carried the stale
pre-recalibration tier and verdict the public page and /servers/{id}/verdict (#19579) withhold.
?risk_tier= matched on those stored tiers, so an alias was listed under a tier its page does not
show, and a pool row's presence in a tier-filtered page disclosed its hidden tier.

Pole A (fix): an alias shows its canonical's tier/verdict; a hidden pool listing (or one whose
canonical is hidden) has risk_tier and verdict None; a tier filter leaves out aliases and pool rows
in SQL, so total and offset count only rows that show that tier; a failed pool read withholds.
Pole B (origin/main): alias own tier, pool tier served, filter matches both -> RED.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, ServerIdentity
from app.security import Principal, get_principal

import org_entity_search_api as O

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Read files from a local directory."
ORG = "11111111-1111-4111-8111-111111111111"
ROWS = (("a_pool", PAY, "HIGH", "BLOCK"), ("c_canon", PLAIN, "HIGH", "BLOCK"),
        ("d_alias", PLAIN, "LOW", "ALLOW"), ("e_high", PLAIN, "HIGH", "REVIEW"),
        ("f_low", PLAIN, "LOW", "ALLOW"), ("g_palias", PAY, "LOW", "ALLOW"))


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    for sid, desc, tier, verdict in ROWS:
        s.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                url="https://example.com/" + sid, risk_tier=tier, verdict=verdict,
                                trust_score=0.4, scan_count=1))
    # d_alias -> c_canon (plain); g_palias (pool text) -> e_high (plain canonical)
    for sid, canon in (("c_canon", "c_canon"), ("d_alias", "c_canon"),
                       ("e_high", "e_high"), ("g_palias", "e_high")):
        s.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                             identity_class="merged", canonical_server_id=canon, rule="test"))
    s.commit()
    return s


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(O.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u1", org_id=ORG, role="viewer")
    return TestClient(app)


def _get(client, **params):
    r = client.get("/search/servers", params={"limit": 200, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_alias_shows_canonical_tier_and_verdict(client):
    by = {r["server_id"]: r for r in _get(client)["servers"]}
    assert "d_alias" in by  # unfiltered search keeps the listing (q reach)
    assert by["d_alias"]["risk_tier"] == "HIGH" and by["d_alias"]["verdict"] == "BLOCK"
    assert by["f_low"]["risk_tier"] == "LOW" and by["f_low"]["verdict"] == "ALLOW"


def test_hidden_pool_listing_withheld(client):
    by = {r["server_id"]: r for r in _get(client)["servers"]}
    assert by["a_pool"]["risk_tier"] is None and by["a_pool"]["verdict"] is None
    # a hidden pool alias with a non-pool canonical answers as itself: withheld (pool_safe_canonical)
    assert by["g_palias"]["risk_tier"] is None and by["g_palias"]["verdict"] is None
    assert by["e_high"]["risk_tier"] == "HIGH"


def test_tier_filter_only_rows_that_show_that_tier(client):
    hi = _get(client, risk_tier="HIGH")
    ids = {r["server_id"] for r in hi["servers"]}
    assert ids == {"c_canon", "e_high"}  # no pool row selected by its hidden tier
    assert hi["total_servers"] == 2
    lo = _get(client, risk_tier="LOW")
    assert {r["server_id"] for r in lo["servers"]} == {"f_low"}  # no alias by its own tier
    assert lo["total_servers"] == 1
    assert all(r["risk_tier"] == "LOW" for r in lo["servers"])


def test_tier_filter_offset_counts_shown_rows_only(client):
    a = _get(client, risk_tier="HIGH", limit=1, offset=0)["servers"]
    b = _get(client, risk_tier="HIGH", limit=1, offset=1)["servers"]
    c = _get(client, risk_tier="HIGH", limit=1, offset=2)["servers"]
    assert len(a) == 1 and len(b) == 1 and c == []
    assert a[0]["server_id"] != b[0]["server_id"]


def test_failed_pool_read_withholds(client, monkeypatch):
    import app.rating_view as RV

    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    for r in _get(client)["servers"]:
        assert r["risk_tier"] is None and r["verdict"] is None

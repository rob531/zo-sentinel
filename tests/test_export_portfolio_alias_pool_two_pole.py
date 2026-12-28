"""GET /api/export/portfolio.csv lists servers, and withholds the tier the public page hides (r11-294).

The authenticated portfolio CSV selected raw mcp_server_registry rows. It wrote every alias
listing (server_identity canonical <> self) with that listing's own stored tier, though its page
shows the canonical's assessment, so the canonical was listed beside its aliases. It also wrote the
pre-recalibration tier, verdict and trust_score of held-back (agent-payments) pool listings, which
the public page and /servers/{id}/verdict (#19579) withhold. A ?risk= filter matched on that
hidden tier, so the listing's presence in a tier-filtered export disclosed the tier. Prod RO
2026-12-27 on main 007843d4cf: 43/250 default rows were aliases, and hidden pool tiers were served
in 2-3 of every 1000 CRITICAL/HIGH rows.

Pole A (fix): aliases left out (canonical kept); hidden pool -> "withheld" with no verdict or
trust_score, and no match on ?risk=; a tier-filtered page still fills past hidden rows; rows in
server_id order; IDENTITY_RESOLVE=0 brings aliases back; a failed pool read withholds every row.
Pole B (origin/main): the alias row and the pool tier are written -> RED.
"""
import csv
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, ServerIdentity
from clerk_m2m_auth import Principal, get_principal

import verdict_export_router as V

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Read files from a local directory."
# server_id order: the two hidden pool listings sort FIRST, so a tier filter must read past them.
ROWS = (("a_pool", PAY, "HIGH"), ("b_pool", PAY, "HIGH"), ("c_canon", PLAIN, "HIGH"),
        ("d_alias", PLAIN, "LOW"), ("e_high", PLAIN, "HIGH"), ("f_low", PLAIN, "LOW"),
        ("g_high", PLAIN, "HIGH"))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    for sid, desc, tier in ROWS:
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=tier, verdict="REVIEW",
                                 trust_score=0.4, scan_count=1))
    for sid in ("c_canon", "d_alias"):
        db.add(ServerIdentity(server_id=sid, base_key="kc", identity_key="kc", identity_class="merged",
                              canonical_server_id="c_canon", rule="test"))
    db.commit()
    app = FastAPI()
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u1", role="user")
    return TestClient(app)


def _rows(client, **params):
    r = client.get("/api/export/portfolio.csv", params=params)
    assert r.status_code == 200
    return list(csv.DictReader(io.StringIO(r.text)))


def test_alias_listing_left_out_canonical_kept(client):
    ids = [r["server_id"] for r in _rows(client)]
    assert "d_alias" not in ids and "c_canon" in ids
    assert "d_alias" not in [r["server_id"] for r in _rows(client, risk="LOW")]


def test_hidden_pool_tier_withheld_unfiltered(client):
    by = {r["server_id"]: r for r in _rows(client)}
    for sid in ("a_pool", "b_pool"):
        assert by[sid]["risk_tier"] == "withheld"
        assert by[sid]["verdict"] == "" and by[sid]["trust_score"] == ""
    assert by["e_high"]["risk_tier"] == "HIGH" and by["e_high"]["verdict"] == "REVIEW"


def test_tier_filter_never_matches_hidden_pool(client):
    ids = [r["server_id"] for r in _rows(client, risk="HIGH")]
    assert ids == ["c_canon", "e_high", "g_high"]


def test_tier_filtered_page_fills_past_hidden_rows(client):
    ids = [r["server_id"] for r in _rows(client, risk="high", limit=2)]
    assert ids == ["c_canon", "e_high"]


def test_rows_in_server_id_order(client):
    ids = [r["server_id"] for r in _rows(client)]
    assert ids == sorted(ids) and len(ids) == 6


def test_kill_switch_keeps_alias_listings(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    by = {r["server_id"]: r for r in _rows(client)}
    assert by["d_alias"]["risk_tier"] == "LOW"
    assert by["a_pool"]["risk_tier"] == "withheld"


def test_failed_pool_read_withholds(client, monkeypatch):
    import app.rating_view as RV

    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    assert all(r["risk_tier"] == "withheld" for r in _rows(client))
    assert _rows(client, risk="HIGH") == []

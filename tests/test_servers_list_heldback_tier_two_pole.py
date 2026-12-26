"""GET /servers (cursor list) must not serve a tier the public page hides (held-back pool).

Prod 2026-12-25 (r11-171, unauth): served_tier.registry_target leaves mcp_server_registry.risk_tier
UNTOUCHED for the agent-payments pool (not hybrid-released), so it holds a stale pre-recalibration
tier. /s/{id}, /mcp, /servers/search, /verdict_summary (#18847) and /servers/ranked-by-risk (#18848)
hide it; this cursor list served it raw: 60/60 sampled hidden servers came back with their registry
tier (5 CRITICAL, 21 HIGH, 13 MEDIUM), e.g. 0bd0564c66238dd3 as HIGH.

Pole A (fix): a hidden row serves risk_tier null + tier_withheld true; a released row serves its
published tier; ordinary rows unchanged; cursor paging unchanged; a failed lookup fails closed.
Pole B (origin/main server_pagination_api.py): the hidden row serves "CRITICAL" -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_pagination_api as SP
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

HIDDEN = "srv_b_x402_hidden"      # pool member, newest version not hybrid -> page hides it
RELEASED = "srv_c_x402_released"  # pool member, newest version hybrid -> page shows it
PLAIN = "srv_a_plain"             # not in the pool
DESC = {HIDDEN: "pay-per-call x402 tools", RELEASED: "x402 paywall tools", PLAIN: "file tools"}
MV = {HIDDEN: "v3.4_4971edc314ed", RELEASED: "v6c_x402_hybrid", PLAIN: "v3.4_4971edc314ed"}
TIER = {HIDDEN: "CRITICAL", RELEASED: "CRITICAL", PLAIN: "CRITICAL"}   # stored (registry) tier
LABEL = {HIDDEN: "CRITICAL", RELEASED: "MEDIUM", PLAIN: "CRITICAL"}    # newest overall_risk label


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    for n, sid in enumerate((HIDDEN, RELEASED, PLAIN), 1):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=DESC[sid], registry_source="npm",
                                 url=f"https://github.com/o/{sid}", risk_tier=TIER[sid], verdict="unknown"))
        db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name="overall_risk", model_version=MV[sid],
                               label=LABEL[sid], label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                               escalated=False, scored_at=datetime(2026, 12, 20)))
    db.commit()
    return db


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(SP.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _rows(c, q=""):
    r = c.get("/servers?limit=100" + q)
    assert r.status_code == 200, r.text
    return {x["server_id"]: x for x in r.json()["servers"]}


def test_hidden_row_serves_no_tier(client):
    assert _rows(client)[HIDDEN]["risk_tier"] is None


def test_hidden_row_is_flagged_withheld(client):
    assert _rows(client)[HIDDEN]["tier_withheld"] is True


def test_hidden_tier_absent_from_row(client):
    assert "CRITICAL" not in str(_rows(client)[HIDDEN])


def test_hidden_row_withheld_when_reached_by_cursor(client):
    # the prod probe reached each hidden server with cursor = just before its id
    r = client.get(f"/servers?limit=1&cursor={PLAIN}").json()["servers"]
    assert [x["server_id"] for x in r] == [HIDDEN] and r[0]["risk_tier"] is None


def test_released_row_serves_published_tier(client):
    d = _rows(client)[RELEASED]
    assert d["risk_tier"] == "MEDIUM" and d["tier_withheld"] is False


def test_plain_row_unchanged(client):
    d = _rows(client)[PLAIN]
    assert d["risk_tier"] == "CRITICAL" and d["verdict"] == "unknown" and d["tier_withheld"] is False


def test_paging_and_total_unchanged(client):
    j = client.get("/servers?limit=2").json()
    assert [x["server_id"] for x in j["servers"]] == [PLAIN, HIDDEN]
    assert j["next_cursor"] == HIDDEN and j["total"] == 3
    j2 = client.get(f"/servers?limit=2&cursor={j['next_cursor']}").json()
    assert [x["server_id"] for x in j2["servers"]] == [RELEASED] and j2["next_cursor"] is None


def test_allowlist_without_hybrid_hides_released_row_too(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.4_4971edc314ed")
    rows = _rows(client)
    assert rows[RELEASED]["risk_tier"] is None and rows[RELEASED]["tier_withheld"] is True
    assert rows[PLAIN]["risk_tier"] == "CRITICAL"


def test_lookup_failure_fails_closed(client, monkeypatch):
    import server_registry_search_api as SR

    def boom(*a, **k):
        raise RuntimeError("db hiccup")
    monkeypatch.setattr(SR, "_payments_pool_tiers", boom)
    rows = _rows(client)
    assert rows[HIDDEN]["risk_tier"] is None and rows[RELEASED]["risk_tier"] is None
    assert rows[HIDDEN]["tier_withheld"] is True
    assert rows[PLAIN]["risk_tier"] == "CRITICAL"

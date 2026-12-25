"""GET /verdict_summary/{id} must not serve a tier the public page hides (held-back pool).

Prod 2026-12-25 (r11-169, unauth): the agent-payments pool (served_tier.held_back, not
hybrid-released) has its labels hidden on /s/{id}, the MCP tool and every raw-score route, and
/verdict_summary already dropped its axes via shown_scores. But it copied risk_tier straight from
mcp_server_registry, which served_tier.registry_target leaves UNTOUCHED for the pool, so it served
the stale pre-recalibration tier: 1,230 hidden scored servers, 540 HIGH/CRITICAL, 6 of 6 sampled
leaked while 15 other per-server routes hid them.

Pole A (fix): hidden -> risk_tier null + tier_withheld true; released hybrid and ordinary servers
unchanged. Pole B (origin/main verdict_summary_api.py): the hidden case serves "CRITICAL" -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

import verdict_summary_api

HIDDEN = "srv_x402_hidden"      # pool member, newest version not hybrid -> page hides it
RELEASED = "srv_x402_released"  # pool member, newest version hybrid -> page shows it
PLAIN = "srv_plain"             # not in the pool
DESC = {HIDDEN: "pay-per-call x402 tools", RELEASED: "x402 paywall tools", PLAIN: "file tools"}
MV = {HIDDEN: "v3.4_4971edc314ed", RELEASED: "v6c_x402_hybrid", PLAIN: "v3.4_4971edc314ed"}
TIER = {HIDDEN: "CRITICAL", RELEASED: "MEDIUM", PLAIN: "HIGH"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    for sid in (HIDDEN, RELEASED, PLAIN):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=DESC[sid], registry_source="npm",
                                 url=f"https://github.com/o/{sid}", risk_tier=TIER[sid], confidence=0.9))
        for ax, lab in (("overall_risk", TIER[sid]), ("auth_strength", "WEAK")):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, model_version=MV[sid], label=lab,
                                   label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                                   escalated=False, scored_at=datetime(2026, 12, 20)))
    db.commit()
    app = FastAPI()
    app.include_router(verdict_summary_api.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _get(c, sid):
    r = c.get(f"/verdict_summary/{sid}")
    assert r.status_code == 200, r.text
    return r.json()


def test_hidden_pool_server_serves_no_tier(client):
    assert _get(client, HIDDEN)["risk_tier"] is None


def test_hidden_pool_server_is_flagged_withheld(client):
    assert _get(client, HIDDEN).get("tier_withheld") is True


def test_hidden_pool_server_serves_no_axes(client):
    # already true before the fix (shown_scores); the tier must agree with the axes
    assert _get(client, HIDDEN)["axes"] == {}


def test_released_hybrid_server_keeps_its_tier(client):
    d = _get(client, RELEASED)
    assert d["risk_tier"] == "MEDIUM" and d.get("tier_withheld") is False
    assert d["axes"]["overall_risk"]["label"] == "MEDIUM"


def test_plain_server_unchanged(client):
    d = _get(client, PLAIN)
    assert d["risk_tier"] == "HIGH" and d.get("tier_withheld") is False
    assert d["axes"]["overall_risk"]["label"] == "HIGH"


def test_unknown_server_still_404(client):
    assert client.get("/verdict_summary/nope").status_code == 404


def test_hidden_pool_server_serves_no_confidence(client):
    assert _get(client, HIDDEN)["overall_risk"] is None


def test_plain_server_keeps_confidence(client):
    assert _get(client, PLAIN)["overall_risk"] == 0.9


def test_allowlist_without_hybrid_hides_the_released_server_too(client, monkeypatch):
    # kill switch armed without the hybrid version: the page then serves no hybrid row, so the
    # released server is hidden again and so is its tier
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.4_4971edc314ed")
    d = _get(client, RELEASED)
    assert d["risk_tier"] is None and d["tier_withheld"] is True
    assert _get(client, PLAIN)["risk_tier"] == "HIGH"


def test_pool_server_with_no_scores_serves_no_tier(client):
    # the page shows "under recalibration" for a pool member with no servable score
    from app.db import get_session as gs
    db = client.app.dependency_overrides[gs]()
    db.add(McpServerRegistry(server_id="srv_x402_new", name="n", description="x402 tools",
                             registry_source="npm", url="https://github.com/o/n", risk_tier="HIGH"))
    db.commit()
    d = _get(client, "srv_x402_new")
    assert d["risk_tier"] is None and d["tier_withheld"] is True

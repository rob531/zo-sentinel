"""GET /verdict_summary/{id} must not publish the registry's placeholder confidence 0.0 as overall_risk.

Prod 2026-12-27 (r11-281, unauth): /verdict_summary serves mcp_server_registry.confidence as
"overall_risk". 66,524 of the 66,647 tiered registry rows with a non-null confidence hold exactly 0.0,
all with verdict 'unknown': a placeholder written for rows with no verdict of their own, not a
measurement. That covers 5,023 CRITICAL and 18,785 HIGH. Live, 7da11c75986a0e2fc937797c06b8ca8a served
{"overall_risk": 0.0, "risk_tier": "HIGH"}, while its sibling HIGH 7da18ca23a068a22 (confidence NULL)
served overall_risk null. A client reading the scalar sees zero risk on a HIGH/CRITICAL server.

Pole A (fix): placeholder (0.0 with verdict unknown/empty) -> null; a real confidence, a 0.0 with a
verdict of its own, and a NULL confidence are served exactly as before; risk_tier untouched.
Pole B (origin/main verdict_summary_api.py): the placeholder serves 0.0 -> RED.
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

# server_id -> (verdict, confidence, risk_tier)
ROWS = {
    "srv_placeholder_critical": ("unknown", 0.0, "CRITICAL"),
    "srv_placeholder_high_case": ("Unknown ", 0.0, "HIGH"),
    "srv_placeholder_no_verdict": (None, 0.0, "HIGH"),
    "srv_real_conf": ("malicious", 0.37, "HIGH"),
    "srv_unknown_real_conf": ("unknown", 0.37, "MEDIUM"),
    "srv_verdict_zero": ("safe", 0.0, "LOW"),
    "srv_null_conf": ("unknown", None, "HIGH"),
    "srv_placeholder_unassessed": ("unknown", 0.0, "unassessed"),
    "srv_empty_verdict_real_conf": ("", 0.37, "MEDIUM"),
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    for sid, (verdict, conf, tier) in ROWS.items():
        db.add(McpServerRegistry(server_id=sid, name=sid, description="file tools", registry_source="npm",
                                 url=f"https://github.com/o/{sid}", verdict=verdict, risk_tier=tier,
                                 confidence=conf))
        n += 1
        db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name="overall_risk", model_version="v3.4_4971edc314ed",
                               label=tier, label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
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


@pytest.mark.parametrize("sid", ["srv_placeholder_critical", "srv_placeholder_high_case",
                                 "srv_placeholder_no_verdict", "srv_placeholder_unassessed"])
def test_placeholder_confidence_is_not_served_as_zero_risk(client, sid):
    d = _get(client, sid)
    assert d["overall_risk"] is None
    assert d["risk_tier"] == ROWS[sid][2]          # the tier itself is untouched
    assert d["tier_withheld"] is False


def test_placeholder_matches_the_null_confidence_sibling(client):
    # the 7da11c / 7da18c pair: both HIGH, both unassessed -> the same overall_risk
    assert _get(client, "srv_placeholder_high_case")["overall_risk"] == _get(client, "srv_null_conf")["overall_risk"]


@pytest.mark.parametrize("sid,want", [("srv_real_conf", 0.37), ("srv_unknown_real_conf", 0.37),
                                      ("srv_verdict_zero", 0.0), ("srv_null_conf", None),
                                      ("srv_empty_verdict_real_conf", 0.37)])
def test_real_values_served_unchanged(client, sid, want):
    d = _get(client, sid)
    if want is None:
        assert d["overall_risk"] is None
    else:
        assert d["overall_risk"] == pytest.approx(want)
    assert d["risk_tier"] == ROWS[sid][2]


def test_unknown_server_still_404(client):
    assert client.get("/verdict_summary/nope").status_code == 404

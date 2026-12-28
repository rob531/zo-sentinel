"""GET /api/servers/{id}/freshness withholds a held-back pool listing, as GET /api/verdict/{id} does (r11-337).

/api/verdict (#19579 rule, _withheld_ids) serves a scored held-back (agent-payments) pool listing as
status "withheld": scored_at None, model_version None. /freshness still reported that listing's own
rows: last_scored_at, model_version and FRESH/STALE. is_fresh() is the keyed/badge gate, so a
rating the public page hides could pass it. Prod measure: D:/zo/runs/r11_337/measure.py.

Pole A (fix): a scored pool listing -> last_scored_at None, model_version None, UNKNOWN,
tier_withheld True, is_fresh False; equals /api/verdict's nulls; a failed pool read withholds; an
unscored pool listing stays plain UNKNOWN (verdict: unassessed); a hybrid-released pool listing is
shown (FRESH); plain listings are unchanged.
Pole B (before): the pool listing reports its own FRESH row -> RED.
"""
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

import freshness_metadata_api as F
import served_tier as S
import verdict_breakdown_api as V

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Pay per tool call, non-custodial settlement."
POOL, POOL_NEVER, POOL_REL, SOLO = "p_pool", "p_pool_never", "p_pool_released", "s_solo"
MV = "v3.4_test"
HYB = sorted(S.HYBRID_MODEL_VERSIONS)[0]
NOW = datetime.utcnow()


@pytest.fixture
def db(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FRESHNESS_SLA_DAYS", "7")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    rows = {POOL: (PAY, [(MV, 1)]), POOL_NEVER: (PAY, []), POOL_REL: (PAY, [(HYB, 1)]),
            SOLO: (PLAIN, [(MV, 1)])}
    n = 0
    for sid, (desc, scored) in rows.items():
        s.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                url="https://example.com/" + sid, risk_tier="LOW" if scored else None,
                                scan_count=1))
        for mv, age in scored:
            for axis in ("overall_risk", "maintainer_trust"):
                n += 1
                s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label="LOW", label_index=0,
                                      p_top=0.9, model_version=mv, scored_at=NOW - timedelta(days=age)))
    s.commit()
    return s


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(F.router)
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _fr(client, sid):
    r = client.get(f"/api/servers/{sid}/freshness")
    assert r.status_code == 200, (sid, r.status_code, r.text)
    return r.json()


def test_scored_pool_listing_is_withheld(client, db):
    f = _fr(client, POOL)
    assert f["last_scored_at"] is None and f["model_version"] is None
    assert f["sla_status"] == "UNKNOWN" and f.get("tier_withheld") is True
    assert F.is_fresh(db, POOL) is False     # the badge gate fails closed


def test_matches_api_verdict_withheld(client):
    f = _fr(client, POOL)
    v = client.get(f"/api/verdict/{POOL}").json()
    assert v["status"] == "withheld"
    assert f["server_id"] == v["server_id"]
    assert f["last_scored_at"] == v["scored_at"] and f["model_version"] == v["model_version"]


def test_failed_pool_read_withholds(client, monkeypatch):
    monkeypatch.setattr("app.rating_view._held_back_ids",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("pool read failed")))
    assert _fr(client, SOLO).get("tier_withheld") is True


def test_unscored_pool_and_released_and_plain(client):
    u = _fr(client, POOL_NEVER)
    assert u["sla_status"] == "UNKNOWN" and "tier_withheld" not in u   # verdict: unassessed
    r = _fr(client, POOL_REL)
    assert r["sla_status"] == "FRESH" and r["model_version"] == HYB and "tier_withheld" not in r
    s = _fr(client, SOLO)
    assert s["sla_status"] == "FRESH" and s["model_version"] == MV and "tier_withheld" not in s

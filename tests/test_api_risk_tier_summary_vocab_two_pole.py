"""Two-pole test: authenticated /api/risk_tier_summary counts servers by their newest
overall_risk label (r11-178).

Prod (2026-12-25): overall_risk rows carry LOW/MEDIUM/HIGH/CRITICAL (1,205,781 of
1,205,785 rows; 4 NULL), but the route counted only a seven-label trust vocabulary
(TRUSTED_GENERAL .. INSUFFICIENT) that no row carries, so every tier read 0 and total 0
over 463,320 scored servers. It also counted history rows, not servers.

Pole A (this branch): newest row per server, stored vocabulary, unrecognised labels
counted (never dropped), 503 while the snapshot is warming.
Pole B (origin/main): tiers all 0 and total 0 for 3 scored servers -> FAIL.
"""
from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import risk_tier_summary_dashboard as M
from app.db import Base, get_session
from app.models import McpLlmAxisScore

T0 = datetime(2026, 12, 1)
# (id, server, label, model_version, day offset)
ROWS = [
    (1, "a", "HIGH", "v3.0_40974559", 0),        # a: history HIGH ...
    (2, "a", "HIGH", "v3.4_4971edc314ed", 1),
    (3, "a", "MEDIUM", "v5_lifecycle_20261024", 2),  # ... newest MEDIUM
    (4, "b", "CRITICAL", "v3.4_4971edc314ed", 0),
    (5, "c", "LOW", "v3.0_40974559", 0),
    (6, "c", "CRITICAL", "v6c_x402_hybrid", 3),  # c: newest CRITICAL
    (7, "d", None, "v3.0_40974559", 0),          # d: NULL label -> unrecognised
]


def _client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with TS() as s:
        for i, sid, lbl, mv, d in ROWS:
            s.add(McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk", label=lbl,
                                  model_version=mv, scored_at=T0 + timedelta(days=d)))
        s.add(McpLlmAxisScore(id=99, server_id="a", axis_name="auth_strength", label="LOW",
                              model_version="v3.0_40974559", scored_at=T0))
        s.commit()
    app = FastAPI(); app.include_router(M.router)

    def _sess():
        d = TS()
        try:
            yield d
        finally:
            d.close()
    app.dependency_overrides[get_session] = _sess
    app.dependency_overrides[M.get_principal] = lambda: M.Principal(user_id="t", role="admin")
    snap = getattr(M, "_snapshot", None)
    if snap is not None:
        snap._session_factory = TS
        snap.start = lambda: None
        snap._thread = None
    return TestClient(app), snap


def _warm(snap):
    if snap is not None:
        assert snap.refresh_if_stale(force=True), snap._last_error


def test_counts_servers_by_newest_label_in_stored_vocabulary():
    c, snap = _client(); _warm(snap)
    j = c.get("/api/risk_tier_summary").json()
    assert j["tiers"] == {"LOW": 0, "MEDIUM": 1, "HIGH": 0, "CRITICAL": 2}, j
    assert j["total"] == 3, j
    assert j.get("stale") is False and j.get("computed_at"), j


def test_unrecognised_label_is_counted_not_dropped():
    c, snap = _client(); _warm(snap)
    j = c.get("/api/risk_tier_summary").json()
    assert j.get("unrecognised_label_servers") == 1, j
    assert j["total"] + j["unrecognised_label_servers"] == 4, j


def test_warming_is_503_not_a_fabricated_zero():
    c, snap = _client()
    r = c.get("/api/risk_tier_summary")
    assert r.status_code == 503, (r.status_code, r.text)


def test_unauthenticated_still_401():
    c, snap = _client()
    c.app.dependency_overrides.pop(M.get_principal)
    assert c.get("/api/risk_tier_summary").status_code == 401

"""Scoring consistency compares the stored tier with the tier the live rule publishes."""
from __future__ import annotations

import os
import pathlib
import sys
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

NOW = datetime(2026, 12, 1)


@pytest.fixture()
def ctx():
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session
    from app.main import app
    from app.models import McpLlmAxisScore, McpServerRegistry

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    make = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    rows = [  # server, axis, label, model version, scored at
        ("match", "overall_risk", "LOW", "old", NOW - timedelta(days=30)),
        ("match", "overall_risk", "HIGH", "new", NOW),
        ("match", "auth_strength", "WEAK", "new", NOW),
        ("stale", "overall_risk", "HIGH", "new", NOW),
        ("capped", "overall_risk", "CRITICAL", "new", NOW),
        ("held", "overall_risk", "HIGH", "new", NOW),
        ("untimed", "overall_risk", "LOW", "a", None),
        ("untimed", "overall_risk", "HIGH", "b", None),
    ]
    with make() as s:
        s.add_all([
            McpServerRegistry(server_id="match", name="Match", risk_tier="HIGH"),
            McpServerRegistry(server_id="stale", name="Stale", risk_tier="LOW"),
            McpServerRegistry(server_id="capped", name="Capped", risk_tier="MEDIUM",
                              url="https://github.com/stripe/agent-toolkit"),
            McpServerRegistry(server_id="held", name="x402 gateway", risk_tier="CRITICAL"),
            McpServerRegistry(server_id="untimed", name="Untimed", risk_tier="HIGH"),
            McpServerRegistry(server_id="bare"),
        ])
        s.add_all([McpLlmAxisScore(id=i, server_id=a, axis_name=b, label=c, model_version=d, scored_at=e)
                   for i, (a, b, c, d, e) in enumerate(rows, 1)])
        s.commit()

    def _session():
        with make() as s:
            yield s

    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_session] = _session
    try:
        yield TestClient(app, raise_server_exceptions=False), make
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def _get(ctx, sid):
    r = ctx[0].get(f"/servers/{sid}/scoring-consistency")
    assert r.status_code == 200, r.text
    return r.json()


def test_match_uses_the_newest_model_version(ctx):
    body = _get(ctx, "match")
    assert body["consistency_score"] == 1.0 and body["derived_risk_tier"] == 3
    assert body["overall_risk_axis"]["label"] == "HIGH"
    assert body["derived_axes"] == [{"axis_name": "auth_strength", "label": "WEAK"}]


def test_stale_stored_tier_scores_lower(ctx):
    assert _get(ctx, "stale")["consistency_score"] == 0.33


def test_publisher_cap_is_reported_and_consistent(ctx):
    body = _get(ctx, "capped")
    assert body["consistency_score"] == 1.0 and body["derived_risk_tier"] == 2
    assert body["trust_override"] == {
        "triggered": True, "tier": "MEDIUM", "reason": "verified_publisher:github_org"}


def test_row_without_scores_or_name_answers(ctx):
    body = _get(ctx, "bare")
    assert body["status"] == "unassessed" and body["consistency_score"] is None


def test_labels_hidden_on_the_page_are_hidden_here(ctx):
    body = _get(ctx, "held")
    assert body["status"] == "under_recalibration" and body["derived_axes"] == []
    assert body["sft_risk_tier"] is None and body["derived_risk_tier"] == 0
    assert body["overall_risk_axis"]["label"] == "unknown" and body["consistency_score"] is None


def test_unknown_server_is_404(ctx):
    assert ctx[0].get("/servers/nope/scoring-consistency").status_code == 404


def test_anomalies_list_only_the_mismatch(ctx):
    body = ctx[0].get("/scoring/consistency-anomalies").json()
    assert body["total"] == 1 and body["results"][0]["server_id"] == "stale"


@pytest.mark.parametrize("allowlist", [None, ["old", "a"]])
def test_newest_version_matches_the_public_page(ctx, monkeypatch, allowlist):
    import scoring_consistency_audit_api as m
    import verdict_breakdown_api as v
    from app.models import McpLlmAxisScore
    for mod in (m, v):
        monkeypatch.setattr(mod, "serving_model_allowlist", lambda: allowlist)
    with ctx[1]() as s:
        for sid in ("match", "stale", "untimed", "bare"):
            mine = m._newest_served(s.query(McpLlmAxisScore).filter_by(server_id=sid).all())
            assert (mine[0].model_version if mine else None) == v._latest_model_version(s, sid)

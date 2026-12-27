"""A held-back pool alias listing does not answer with a non-pool canonical's tier (r11-227).

The held-back (agent-payments) pool is keyed by LISTING text (served_tier.held_back on
name/description/url), so one server's npm listing can be in the pool while its github canonical is
not. #19491/#19493 answer every alias with its canonical's assessment; for such a pool alias that
served the canonical's tier and axes for a listing the pool hides. On prod 2026-12-26 (read-only,
main 6f0b5498 in-process): 241 pool alias listings whose canonical is not in the pool (142 with a
HIGH or CRITICAL canonical); /verdict_summary/ab57ee24 (monospay-mcp, npm) went from
tier_withheld=true on ce5db1ea to risk_tier HIGH, tier_withheld=false.

Pole A (fix): the pool alias answers as itself, so the pool rule withholds it on all ten routes; a
non-pool alias of the same canonical still answers with the canonical (#19491 kept); a pool alias of
a pool canonical stays withheld; a hybrid-released pool alias (which the pool shows) keeps the
canonical answer. Pole B (origin/main): the pool alias serves the canonical's
CRITICAL -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

import axis_scores_query_api
import entity_detail_view
import scoring_consistency_audit_api
import scoring_timeline_api
import server_axis_scores_summary_router
import server_risk_axes_api
import server_scoring_status_api
import verdict_export_router
import verdict_summary_api
from clerk_m2m_auth import get_principal

CANON, POOL_ALIAS, PLAIN_ALIAS, REL_ALIAS = "canon_gh", "pool_npm", "plain_glama", "rel_npm"
PCANON, PCANON_ALIAS = "pcanon_gh", "pcanon_npm"
MV = "v3.4_4971edc314ed"
HYB = "v6c_x402_hybrid"
PAY = "MCP server for monospay - AI agent payments."

ROUTES = ["/verdict_summary/{}", "/entity/{}", "/servers/{}/scoring-consistency",
          "/servers/{}/risk_axes", "/servers/{}/axis-scores-summary", "/axis-scores/summary/{}",
          "/axis-scores/servers/{}", "/servers/{}/scoring-timeline", "/servers/{}/scoring-status",
          "/export/{}"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    # CANON's text is not in the pool; POOL_ALIAS's is (and carries a stale cached HIGH tier).
    for sid, desc, tier in ((CANON, "Pay per tool call, non-custodial settlement.", "CRITICAL"),
                            (POOL_ALIAS, PAY, "HIGH"),
                            (PLAIN_ALIAS, "Pay per tool call, non-custodial settlement.", None),
                            (PCANON, PAY, "HIGH"), (PCANON_ALIAS, PAY, "HIGH"), (REL_ALIAS, PAY, "MEDIUM")):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=tier, scan_count=1))
    n = 0
    for sid, tier in ((CANON, "CRITICAL"), (PCANON, "CRITICAL")):
        for ax, lab in (("overall_risk", tier), ("auth_strength", "WEAK")):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, model_version=MV, label=lab,
                                   label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                                   escalated=False, scored_at=datetime(2026, 12, 20)))
    # REL_ALIAS is a pool listing whose served version is hybrid-released: the pool shows it.
    db.add(McpLlmAxisScore(id=99, server_id=REL_ALIAS, axis_name="overall_risk", model_version=HYB,
                           label="MEDIUM", label_index=1, p_top=0.7, escalated=False,
                           scored_at=datetime(2026, 12, 21)))
    for sid, canon in ((CANON, CANON), (POOL_ALIAS, CANON), (PLAIN_ALIAS, CANON),
                       (PCANON, PCANON), (PCANON_ALIAS, PCANON), (REL_ALIAS, CANON)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged", canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    for m in (verdict_summary_api, entity_detail_view, scoring_consistency_audit_api,
              server_risk_axes_api, server_axis_scores_summary_router, axis_scores_query_api,
              scoring_timeline_api, server_scoring_status_api, verdict_export_router):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: None
    return TestClient(app)


def _texts(c, sid):
    return {p: (r.status_code, r.text) for p in ROUTES for r in [c.get(p.format(sid))]}


@pytest.mark.parametrize("sid", [POOL_ALIAS, PCANON_ALIAS])
def test_pool_alias_serves_no_tier_on_any_route(client, sid):
    for path, (st, body) in _texts(client, sid).items():
        assert "CRITICAL" not in body and "HIGH" not in body, (path, st, body[:300])


def test_pool_alias_verdict_summary_withheld(client):
    b = client.get("/verdict_summary/" + POOL_ALIAS).json()
    assert b["tier_withheld"] is True and b["risk_tier"] is None and b["overall_risk"] is None
    assert b["server_id"] == POOL_ALIAS
    assert client.get("/servers/%s/scoring-status" % POOL_ALIAS).json()["status"]["server_id"] == POOL_ALIAS


def test_released_pool_alias_keeps_canonical_answer(client):
    # #19491 unchanged for a pool alias the pool already shows (hybrid-released).
    b = client.get("/verdict_summary/" + REL_ALIAS).json()
    assert b["server_id"] == CANON and b["risk_tier"] == "CRITICAL" and b["tier_withheld"] is False


def test_plain_alias_still_answers_with_canonical(client):
    b = client.get("/verdict_summary/" + PLAIN_ALIAS).json()
    assert b["server_id"] == CANON and b["risk_tier"] == "CRITICAL" and b["tier_withheld"] is False
    assert client.get("/servers/%s/scoring-status" % PLAIN_ALIAS).json()["status"]["server_id"] == CANON


def test_canonical_itself_unchanged(client):
    b = client.get("/verdict_summary/" + CANON).json()
    assert b["risk_tier"] == "CRITICAL" and b["tier_withheld"] is False


def test_pool_read_failure_answers_as_listing(client, monkeypatch):
    import app.rating_view as RV

    def boom(db, ids):
        raise RuntimeError("registry read failed")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    assert RV.pool_safe_canonical(client.app.dependency_overrides[get_session](), PLAIN_ALIAS) == PLAIN_ALIAS

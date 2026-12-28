"""Perspective page rows show what each server's public page shows (r11-240).

GET /api/perspectives/adhoc/servers and /api/perspectives/{id}/servers (any signed-in user)
serialised every page row from the LISTING's own registry row: its risk_tier, verdict and
trust_score. On prod 2026-12-26 (read-only, origin/main 255d63ec, D:/zo/runs/r11_240/
measure2.py, 60 sampled members of the saved perspectives per cohort, vs the rendered rule of
app.public_pages: held_back -> "Under recalibration", else load_public_view(canonical_of).tier):
  held-back agent-payments listings: 19/60 rows contradict the page (10 listed with a tier
    the page hides);
  alias listings: 8/60 contradict (4 HIGH/CRITICAL servers listed lower);
  plain servers: 1/60.
Fix replay on the same rows: 0/60, 0/60, 0/60.

Pole A (fix): an alias row carries its canonical's tier and verdict (and canonical_server_id);
a hidden pool row carries no tier, verdict or trust_score (tier_withheld); a hybrid-released
pool row keeps its released tier (and a tier-valued verdict follows it); the cheap SWR page path agrees with the full path; when the
identity/pool read fails, no row claims a tier (tier_unavailable). Pole B (origin/main): RED.
A plain server row is unchanged (passes on both).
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
from verdict_breakdown_api import Principal, get_principal

import perspective_query_api as PQ

CANON, ALIAS, POOL, REL = "canon_gh", "alias_glama", "pool_npm", "rel_npm"
PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Weather lookup server for forecasts."
HYB = "v6c_x402_hybrid"


@pytest.fixture
def env(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    s = TS()
    for sid, desc, tier, ts in ((CANON, PLAIN, "CRITICAL", 0.2), (ALIAS, PLAIN, "LOW", 0.9),
                                (POOL, PAY, "CRITICAL", 0.1), (REL, PAY, "HIGH", 0.3)):
        s.add(McpServerRegistry(server_id=sid, name="weather " + sid, description=desc,
                                registry_source="x", url="https://example.com/" + sid,
                                risk_tier=tier, verdict=tier, trust_score=ts, scan_count=1))
    for i, (sid, mv, lab) in enumerate(((CANON, "v5_old", "CRITICAL"),
                                        (POOL, "v5_old", "CRITICAL"),
                                        (REL, HYB, "MEDIUM")), 1):
        s.add(McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk", model_version=mv,
                              label=lab, label_index=1, p_top=0.7, escalated=False,
                              scored_at=datetime(2026, 12, 20)))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON)):
        s.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                             identity_class="merged", canonical_server_id=canon, rule="test"))
    s.commit()

    def _sess():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI(); app.include_router(PQ.router)
    app.dependency_overrides[get_session] = _sess
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u", role="public")
    yield TestClient(app), s
    s.close()


def rows(c):
    r = c.get("/api/perspectives/adhoc/servers?page_size=100")
    assert r.status_code == 200, r.text
    return {x["server_id"]: x for x in r.json()["servers"]}


def test_alias_row_shows_canonical_assessment(env):
    c, _ = env
    a = rows(c)[ALIAS]
    assert a["risk_tier"] == "CRITICAL", a
    assert a["verdict"] == "CRITICAL", a
    assert a.get("canonical_server_id") == CANON, a


def test_hidden_pool_row_withholds_tier(env):
    c, _ = env
    p = rows(c)[POOL]
    assert p["risk_tier"] is None and p["verdict"] is None and p["trust_score"] is None, p
    assert p.get("tier_withheld") is True, p


def test_released_pool_row_keeps_released_tier(env):
    c, _ = env
    r = rows(c)[REL]
    assert r["risk_tier"] == "MEDIUM", r
    assert r["verdict"] == "MEDIUM", r          # not the stale over-rated HIGH
    assert not r.get("tier_withheld"), r


def test_plain_row_unchanged(env):
    c, _ = env
    x = rows(c)[CANON]
    assert (x["risk_tier"], x["verdict"], x["trust_score"]) == ("CRITICAL", "CRITICAL", 0.2), x
    assert "canonical_server_id" not in x and "tier_withheld" not in x


def test_swr_page_path_agrees_with_full_path(env):
    c, s = env
    full = rows(c)
    cheap = {x["server_id"]: x for x in PQ._page_rows(s, {}, 1, 100)}
    assert cheap == full


def test_no_row_claims_a_tier_when_identity_read_fails(env, monkeypatch):
    c, _ = env
    import server_registry_search_api as S

    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(S, "_payments_pool_tiers", boom)
    got = rows(c)
    for sid in (POOL, ALIAS, CANON, REL):
        assert got[sid]["risk_tier"] is None and got[sid]["verdict"] is None, got[sid]
        assert got[sid]["trust_score"] is None and got[sid].get("tier_unavailable") is True

"""The app/ public surfaces apply the pool-safe canonical rule /api/verdict applies (r11-342).

A held-back (agent-payments) pool listing can be an alias of a canonical that is not in the pool
(the pool is keyed by listing text). /api/verdict and /servers/{id}/verdict answer such an alias as
itself, so its tier is withheld (app.rating_view.pool_safe_canonical, #19496). The MCP tool
get_assessment, /badge, /evidence, /versions and the /s/ redirect resolved with plain canonical_of
instead and served the canonical's tier. Prod read-only at main 54f0cfb3: 61 such hidden aliases,
MCP get_assessment showed a tier for 61/61 (19 CRITICAL, 27 HIGH, 15 MEDIUM), /badge for 15.

Pole A (fix): the pool alias shows no tier on any of these surfaces, and /s/ does not redirect it;
a non-pool alias and a hybrid-released pool alias still answer with the canonical. Pole B
(origin/main): get_assessment returns tier CRITICAL for the pool alias -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import mcp_endpoint as M
from app import public_pages as P
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

CANON, POOL_ALIAS, PLAIN_ALIAS, REL_ALIAS = "canon_gh", "pool_npm", "plain_glama", "rel_npm"
MV, HYB = "v3.4_4971edc314ed", "v6c_x402_hybrid"
PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Pay per tool call, non-custodial settlement."
TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("UNRATED_DISPLAY", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    S = sessionmaker(bind=engine)
    s = S()
    for sid, desc, tier in ((CANON, PLAIN, "CRITICAL"), (POOL_ALIAS, PAY, "HIGH"),
                            (PLAIN_ALIAS, PLAIN, None), (REL_ALIAS, PAY, "MEDIUM")):
        s.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                url="https://example.com/" + sid, risk_tier=tier, scan_count=1))
    for n, (ax, lab) in enumerate((("overall_risk", "CRITICAL"), ("auth_strength", "WEAK")), 1):
        s.add(McpLlmAxisScore(id=n, server_id=CANON, axis_name=ax, model_version=MV, label=lab,
                              label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                              escalated=False, scored_at=datetime.now()))
    s.add(McpLlmAxisScore(id=99, server_id=REL_ALIAS, axis_name="overall_risk", model_version=HYB,
                          label="MEDIUM", label_index=1, p_top=0.7, escalated=False,
                          scored_at=datetime.now()))
    for sid in (CANON, POOL_ALIAS, PLAIN_ALIAS, REL_ALIAS):
        s.add(ServerIdentity(server_id=sid, base_key="k", identity_key="k", identity_class="merged",
                             canonical_server_id=CANON, rule="test"))
    s.commit()
    s.close()
    monkeypatch.setattr(P, "_session", lambda: S())
    return S


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(P.router)
    return TestClient(app)


def _assess(sid):
    return M.call_tool("get_assessment", {"server_id": sid})["structuredContent"]


def test_mcp_pool_alias_shows_no_tier(db):
    p = _assess(POOL_ALIAS)
    assert p["tier"] is None and p["status"] == "under_recalibration", p
    assert p["server_id"] == POOL_ALIAS and "requested_server_id" not in p


def test_mcp_plain_and_released_alias_keep_canonical(db):
    for sid in (PLAIN_ALIAS, REL_ALIAS):
        p = _assess(sid)
        assert p["server_id"] == CANON and p["tier"] == "CRITICAL" and p["requested_server_id"] == sid, p


def test_badge_pool_alias_shows_no_tier(client, monkeypatch):
    # Badges show LOW/MEDIUM only (INDEXABLE_TIERS); on prod the 15 leaking badges were MEDIUM canonicals.
    monkeypatch.setattr(P, "INDEXABLE_TIERS", set(TIERS))
    svg = client.get(f"/badge/{POOL_ALIAS}.svg").text
    assert not any(t in svg for t in TIERS), svg
    assert "CRITICAL" in client.get(f"/badge/{PLAIN_ALIAS}.svg").text


def test_page_pool_alias_not_redirected_to_canonical(client):
    r = client.get(f"/s/{POOL_ALIAS}", follow_redirects=False)
    assert r.status_code == 200, r.headers
    assert "CRITICAL" not in r.text
    r = client.get(f"/s/{PLAIN_ALIAS}", follow_redirects=False)
    assert r.status_code in (301, 302) and r.headers["location"] == f"/s/{CANON}"


def test_evidence_pool_alias_shows_no_tier(client):
    r = client.get(f"/evidence/{POOL_ALIAS}")
    assert r.status_code == 200 and "CRITICAL" not in r.text, r.text[:400]
    assert "CRITICAL" in client.get(f"/evidence/{PLAIN_ALIAS}").text


def test_pool_read_failure_fails_closed(db, monkeypatch):
    import app.rating_view as RV

    def boom(*a, **k):
        raise RuntimeError("pool read down")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    p = _assess(POOL_ALIAS)
    assert p["tier"] is None and p["server_id"] == POOL_ALIAS, p

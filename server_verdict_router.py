"""Server verdict router -- endpoints for MCP server risk assessment results.

Backed by the app.db session and the McpServerRegistry model.
"""
from __future__ import annotations
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.paging import MAX_OFFSET
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry
from app.security import Principal, get_principal

router = APIRouter(prefix="/servers", tags=["verdicts"])

class ServerVerdictResponse(BaseModel):
    """Server verdict response model"""
    server_id: str
    name: Optional[str]
    url: Optional[str]
    verdict: Optional[str]
    verdict_reasoning: Optional[str]
    confidence: Optional[float]
    risk_tier: Optional[str]
    last_assessed: Optional[str]
    trust_score: Optional[float]
    # Additive (r11-250): the listing id asked for when it is an alias listing answered by its
    # canonical, and whether the labels are withheld (held-back pool, as on the public page).
    requested_server_id: Optional[str] = None
    tier_withheld: bool = False

def _verdict(server, withheld: bool, requested_id: Optional[str] = None,
             record_tier: Optional[str] = None) -> ServerVerdictResponse:
    """record_tier: the tier a public report, version floor or decided rating states for a held-back
    listing (app.rating_view.record_gates). It shows; the stored labels stay hidden. A held-back (agent-payments) listing whose tier the public page hides keeps its row but
    loses every label: mcp_server_registry.risk_tier/verdict/confidence/trust_score hold a stale
    pre-recalibration verdict for the pool on purpose (app.rating_view.tier_hidden)."""
    return ServerVerdictResponse(
        server_id=server.server_id,
        name=server.name,
        url=server.url,
        verdict=None if withheld else server.verdict,
        verdict_reasoning=None if withheld else server.verdict_reasoning,
        confidence=None if withheld else server.confidence,
        risk_tier=record_tier if withheld else server.risk_tier,
        last_assessed=str(server.last_assessed) if server.last_assessed else None,
        trust_score=None if withheld else server.trust_score,
        requested_server_id=requested_id if requested_id and requested_id != server.server_id else None,
        tier_withheld=withheld and record_tier is None,
    )


def _hidden_ids(sess: Session, ids) -> set:
    """Listings whose tier the public page hides (held-back pool, not hybrid-released). A failed
    pool read withholds every listing asked about: never a tier the pool might hide."""
    from app.rating_view import _held_back_ids, _released_ids
    ids = sorted(set(ids))
    if not ids:
        return set()
    try:
        with sess.begin_nested():
            held = _held_back_ids(sess, ids)
            return held - _released_ids(sess, sorted(held)) if held else set()
    except Exception:  # noqa: BLE001
        return set(ids)


def _record_tiers(sess: Session, hidden) -> dict:
    """{server_id: tier} for the hidden listings a public report, version floor or decided rating names."""
    from app.rating_view import record_gates
    return {s: g["published_overall_risk"] for s, g in record_gates(sess, hidden).items()} if hidden else {}


@router.get("/{server_id}/verdict", response_model=ServerVerdictResponse)
def get_server_verdict(
    server_id: str,
    sess: Session = Depends(get_session),
    principal: Principal = Depends(get_principal)
):
    """Get verdict details for a specific server.

    An alias listing answers with its canonical's verdict (app.rating_view.pool_safe_canonical,
    the rule /verdict_summary and /entity use): on prod 2026-12-26 138/200 alias listings served
    their own stale row (64 of them lower than a HIGH/CRITICAL canonical). A listing in the
    held-back pool serves no labels (27/300 hidden pool listings served a stale tier, r11-250)."""
    server = sess.execute(
        select(McpServerRegistry).where(McpServerRegistry.server_id == server_id)
    ).scalar_one_or_none()

    if not server:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Server not found")

    from app.rating_view import pool_safe_canonical
    canon = pool_safe_canonical(sess, server_id)
    if canon != server_id:
        canon_row = sess.execute(
            select(McpServerRegistry).where(McpServerRegistry.server_id == canon)
        ).scalar_one_or_none()
        if canon_row is not None:
            server = canon_row
    hidden = _hidden_ids(sess, [server.server_id])
    return _verdict(server, server.server_id in hidden, server_id, _record_tiers(sess, hidden).get(server.server_id))

@router.get("/verdicts", response_model=list[ServerVerdictResponse])
def list_server_verdicts(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    sess: Session = Depends(get_session),
    principal: Principal = Depends(get_principal)
):
    """List server verdicts with pagination: one row per server, not per directory listing.

    Alias listings (server_identity) are excluded in SQL before LIMIT/OFFSET, the rule /servers
    uses (#19490): 270/2500 rows of the prod list were alias listings carrying their own stale
    tier (r11-250). Held-back pool rows keep their place but lose their labels (_verdict)."""
    from app.identity import not_alias_sql
    servers = sess.execute(
        # No ORDER BY meant offset pages in plan order: duplicates/skips (r11-147).
        # server_id is the PK, so the order is total and index-served.
        select(McpServerRegistry)
        .where(text(not_alias_sql("mcp_server_registry.server_id")))
        .order_by(McpServerRegistry.server_id)
        .limit(limit)
        .offset(offset)
    ).scalars().all()

    hidden = _hidden_ids(sess, [s.server_id for s in servers])
    records = _record_tiers(sess, hidden)
    return [_verdict(server, server.server_id in hidden, None, records.get(server.server_id)) for server in servers]

# There is deliberately no write route here. Rating changes are decided and recorded
# elsewhere (the decided-changes table and the tier sync); this router only reads.
# tests/test_server_verdict_read_only.py pins that.


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    from sqlalchemy.pool import StaticPool
    from app.db import get_session, engine, Base

    # Test setup
    app.dependency_overrides[get_session] = lambda: get_session().get_bind().connect()

    # Create test database
    Base.metadata.create_all(engine)

    # Test data
    test_server = McpServerRegistry(
        server_id="test-server-1",
        name="Test Server",
        url="https://test.example.com",
        verdict="SAFE",
        verdict_reasoning="Test reasoning",
        confidence=0.95,
        risk_tier="LOW",
        trust_score=0.8,
        last_assessed=None
    )

    # Insert test data
    with engine.connect() as conn:
        conn.execute(test_server.__table__.insert(), [test_server.__dict__])
        conn.commit()

    client = TestClient(app)

    # Test get single verdict
    resp = client.get("/servers/test-server-1/verdict")
    assert resp.status_code == 200
    assert resp.json()["server_id"] == "test-server-1"
    assert resp.json()["verdict"] == "SAFE"

    # Test list verdicts
    resp = client.get("/servers/verdicts")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    print("PASS")

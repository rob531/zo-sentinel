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
from app.models import McpServerRegistry, McpVerdictEditLog
from app.rbac import require_current_role, require_role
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

_EDITABLE = ("verdict", "verdict_reasoning", "confidence", "risk_tier", "trust_score")


class UpdateVerdictRequest(BaseModel):
    """Request model for updating a server's verdict"""
    verdict: str
    verdict_reasoning: str
    confidence: float
    risk_tier: str
    trust_score: Optional[float]

def _verdict(server, withheld: bool, requested_id: Optional[str] = None) -> ServerVerdictResponse:
    """A held-back (agent-payments) listing whose tier the public page hides keeps its row but
    loses every label: mcp_server_registry.risk_tier/verdict/confidence/trust_score hold a stale
    pre-recalibration verdict for the pool on purpose (app.rating_view.tier_hidden)."""
    return ServerVerdictResponse(
        server_id=server.server_id,
        name=server.name,
        url=server.url,
        verdict=None if withheld else server.verdict,
        verdict_reasoning=None if withheld else server.verdict_reasoning,
        confidence=None if withheld else server.confidence,
        risk_tier=None if withheld else server.risk_tier,
        last_assessed=str(server.last_assessed) if server.last_assessed else None,
        trust_score=None if withheld else server.trust_score,
        requested_server_id=requested_id if requested_id and requested_id != server.server_id else None,
        tier_withheld=withheld,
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
    return _verdict(server, server.server_id in _hidden_ids(sess, [server.server_id]), server_id)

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
    return [_verdict(server, server.server_id in hidden) for server in servers]

@router.put("/{server_id}/verdict", response_model=ServerVerdictResponse)
def update_server_verdict(
    server_id: str,
    request: UpdateVerdictRequest,
    sess: Session = Depends(get_session),
    principal: Principal = Depends(require_current_role("admin"))
):
    """Update a server's verdict (admin-only, by the user's current role). Each change is
    recorded in mcp_verdict_edit_log in the same transaction: no record, no change."""
    server = sess.execute(
        select(McpServerRegistry).where(McpServerRegistry.server_id == server_id)
    ).scalar_one_or_none()

    if not server:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Server not found")

    old = {f: getattr(server, f) for f in _EDITABLE}

    server.verdict = request.verdict
    server.verdict_reasoning = request.verdict_reasoning
    server.confidence = request.confidence
    server.risk_tier = request.risk_tier
    if request.trust_score is not None:
        server.trust_score = request.trust_score

    sess.add(McpVerdictEditLog(
        server_id=server.server_id, user_id=principal.user_id, org_id=principal.org_id,
        old_values=old, new_values={f: getattr(server, f) for f in _EDITABLE},
    ))
    sess.commit()

    return ServerVerdictResponse(
        server_id=server.server_id,
        name=server.name,
        url=server.url,
        verdict=server.verdict,
        verdict_reasoning=server.verdict_reasoning,
        confidence=server.confidence,
        risk_tier=server.risk_tier,
        last_assessed=str(server.last_assessed) if server.last_assessed else None,
        trust_score=server.trust_score
    )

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

    # Test update verdict (requires admin role)
    with patch("app.security.get_principal") as mock_principal:
        mock_principal.return_value = Principal(
            user_id="test-admin",
            org_id="test-org",
            role="admin",
            email="admin@example.com"
        )
        update_data = {
            "verdict": "HIGH",
            "verdict_reasoning": "Updated reasoning",
            "confidence": 0.9,
            "risk_tier": "HIGH",
            "trust_score": 0.7
        }
        resp = client.put("/servers/test-server-1/verdict", json=update_data)
        assert resp.status_code == 200
        assert resp.json()["verdict"] == "HIGH"

    # Test unauthorized update
    with patch("app.security.get_principal") as mock_principal:
        mock_principal.return_value = Principal(
            user_id="test-user",
            org_id="test-org",
            role="member",
            email="user@example.com"
        )
        resp = client.put("/servers/test-server-1/verdict", json=update_data)
        assert resp.status_code == 403

    print("PASS")

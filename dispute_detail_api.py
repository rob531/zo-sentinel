"""dispute_detail_api.py -- Read-only detail router for score disputes.

Exposes GET /disputes/log, GET /disputes/{dispute_id} and GET /disputes/{dispute_id}/axes.
All are public, so they return the public dispute record only: account
identifiers and reviewer notes stay on the signed-in and admin routes in
score_dispute_api.py. The reason shown is public_reason, which the reviewer
writes for publication; admin_note is never returned here.
Mounted via _OPTIONAL_ROUTERS in app/main.py (exports `router`).
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Path, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry

router = APIRouter(prefix="/disputes", tags=["disputes"])

_USER_ID_HEADER = os.getenv("USER_ID_HEADER", "X-User-ID")

# mcp_score_disputes.id is a Postgres INTEGER and the id is bound as ::INTEGER,
# so a path id outside int4 raised NumericValueOutOfRange -> unauth 500
# (r11-99: /disputes/2147483648, /disputes/2**63 and /disputes/-2147483649 all
# 500 in prod). No row can hold an id outside int4, so refusing one with 422
# changes no answer; ids inside int4 (0, negatives) still reach the 404.
MIN_DISPUTE_ID = -(2**31)
MAX_DISPUTE_ID = 2**31 - 1


def get_user_id(x_user_id: Optional[str] = Header(None, alias=_USER_ID_HEADER)) -> str:
    if not x_user_id:
        raise HTTPException(status_code=400, detail=f"{_USER_ID_HEADER} header required")
    return x_user_id.strip()


# ===================== Pydantic models =====================
class DisputeDetailResponse(BaseModel):
    id: int
    server_id: str
    server_name: Optional[str] = None
    proposed_overall_risk: str
    proposed_axes: Optional[dict] = None
    reason_category: str
    explanation: str
    status: str
    public_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None


class DecidedDispute(BaseModel):
    id: int
    server_id: str
    reason_category: str
    proposed_overall_risk: str
    status: str
    public_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None


class DisputeLogResponse(BaseModel):
    decided: int
    open: int
    limit: int
    offset: int
    disputes: list[DecidedDispute]


class AxisEntry(BaseModel):
    axis_name: str
    label: str


class DisputeAxesResponse(BaseModel):
    dispute_id: int
    proposed_overall_risk: str
    axes: list[AxisEntry]


# ===================== Helpers =====================
def _dispute_to_detail(d: McpScoreDispute, server_name: Optional[str] = None) -> DisputeDetailResponse:
    return DisputeDetailResponse(
        id=d.id,
        server_id=d.server_id,
        server_name=server_name,
        proposed_overall_risk=d.proposed_overall_risk,
        proposed_axes=d.proposed_axes,
        reason_category=d.reason_category,
        explanation=d.explanation,
        status=d.status,
        public_reason=d.public_reason,
        created_at=d.created_at,
        resolved_at=d.resolved_at,
    )


def _extract_axes(proposed_axes: Optional[dict]) -> list[AxisEntry]:
    """Flatten proposed_axes JSON dict into axis label+value list."""
    if not proposed_axes:
        return []
    return [
        AxisEntry(axis_name=k, label=str(v))
        for k, v in proposed_axes.items()
        if k and v is not None
    ]


# ===================== Endpoints =====================
# Declared before /{dispute_id} so "log" is never read as a dispute id.
@router.get("/log", response_model=DisputeLogResponse)
def dispute_log(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
    db: Session = Depends(get_session),
) -> DisputeLogResponse:
    """Every decided dispute, newest decision first, for anyone to read. Open disputes are
    counted but not listed. No account identifier and no reviewer note is returned."""
    decided = McpScoreDispute.resolved_at.is_not(None)
    n_decided = db.execute(select(func.count()).select_from(McpScoreDispute).where(decided)).scalar_one()
    n_open = db.execute(select(func.count()).select_from(McpScoreDispute)
                        .where(McpScoreDispute.resolved_at.is_(None))).scalar_one()
    rows = db.execute(select(McpScoreDispute).where(decided)
                      .order_by(McpScoreDispute.resolved_at.desc(), McpScoreDispute.id.desc())
                      .limit(limit).offset(offset)).scalars().all()
    return DisputeLogResponse(
        decided=n_decided, open=n_open, limit=limit, offset=offset,
        disputes=[DecidedDispute(
            id=d.id, server_id=d.server_id, reason_category=d.reason_category,
            proposed_overall_risk=d.proposed_overall_risk, status=d.status,
            public_reason=d.public_reason, created_at=d.created_at, resolved_at=d.resolved_at)
            for d in rows])


@router.get("/{dispute_id}", response_model=DisputeDetailResponse)
def get_dispute_detail(
    dispute_id: int = Path(..., ge=MIN_DISPUTE_ID, le=MAX_DISPUTE_ID),
    db: Session = Depends(get_session),
) -> DisputeDetailResponse:
    """Return the public detail record for a single dispute by ID, including
    server_name from the mcp_server_registry join."""
    dispute = db.execute(
        select(McpScoreDispute).where(McpScoreDispute.id == dispute_id)
    ).scalar_one_or_none()
    if dispute is None:
        raise HTTPException(status_code=404, detail=f"Dispute {dispute_id} not found")

    server_name: Optional[str] = None
    reg = db.get(McpServerRegistry, dispute.server_id)
    if reg is not None:
        server_name = reg.name

    return _dispute_to_detail(dispute, server_name=server_name)


@router.get("/{dispute_id}/axes", response_model=DisputeAxesResponse)
def get_dispute_axes(
    dispute_id: int = Path(..., ge=MIN_DISPUTE_ID, le=MAX_DISPUTE_ID),
    db: Session = Depends(get_session),
) -> DisputeAxesResponse:
    """Return list of proposed axis labels+values from the dispute's proposed_axes JSON."""
    dispute = db.execute(
        select(McpScoreDispute).where(McpScoreDispute.id == dispute_id)
    ).scalar_one_or_none()
    if dispute is None:
        raise HTTPException(status_code=404, detail=f"Dispute {dispute_id} not found")

    return DisputeAxesResponse(
        dispute_id=dispute.id,
        proposed_overall_risk=dispute.proposed_overall_risk,
        axes=_extract_axes(dispute.proposed_axes),
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # Seed: registry rows + two disputes (one open, one resolved)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Stripe MCP",
                            url="https://github.com/stripe/agent-toolkit"))
    s.add(McpServerRegistry(server_id="srv2", name="Example Server",
                            url="https://example.com"))
    s.add(McpScoreDispute(
        id=1, server_id="srv1", submitted_by="alice",
        proposed_overall_risk="MEDIUM",
        proposed_axes={"overall_risk": "MEDIUM", "auth_strength": "STRONG",
                       "data_sensitivity": "LOW"},
        reason_category="axis_error", explanation="Wrong overall risk label.",
        status="pending"))
    s.add(McpScoreDispute(
        id=2, server_id="srv1", submitted_by="bob",
        proposed_overall_risk="LOW",
        proposed_axes={"overall_risk": "LOW", "auth_strength": "STRONG"},
        reason_category="missing_context", explanation="Consider context.",
        status="rejected", resolved_at=datetime(2025, 1, 15, 12, 0, 0)))
    s.commit()
    s.close()

    app = FastAPI()
    app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session

    c = TestClient(app)

    # GET /disputes/1 returns open dispute with correct status + server_name
    r = c.get("/disputes/1")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "pending", j
    assert j["server_name"] == "Stripe MCP", j
    assert j["proposed_overall_risk"] == "MEDIUM", j
    assert j["resolved_at"] is None, j

    # GET /disputes/2 returns resolved dispute with resolved_at non-null
    r = c.get("/disputes/2")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "rejected", j
    assert j["resolved_at"] is not None, j
    assert "2025-01-15" in j["resolved_at"], j

    # GET /disputes/999 returns 404
    r = c.get("/disputes/999")
    assert r.status_code == 404, r.text

    # GET /disputes/1/axes returns axis breakdown from proposed_axes
    r = c.get("/disputes/1/axes")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["dispute_id"] == 1, j
    assert j["proposed_overall_risk"] == "MEDIUM", j
    axes = j["axes"]
    assert len(axes) == 3, j
    axis_names = {a["axis_name"] for a in axes}
    assert "overall_risk" in axis_names, j
    assert "auth_strength" in axis_names, j
    assert "data_sensitivity" in axis_names, j

    # GET /disputes/2/axes
    r = c.get("/disputes/2/axes")
    assert r.status_code == 200, r.text
    j = r.json()
    assert len(j["axes"]) == 2, j

    # GET /disputes/999/axes returns 404
    r = c.get("/disputes/999/axes")
    assert r.status_code == 404, r.text

    print("PASS")

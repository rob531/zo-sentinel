"""HTTP surface for unauthenticated-access source rollups."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import get_unauth_access_rollup as _get_rollup
except ImportError:
    try:
        from .logic import get_rollup as _get_rollup
    except ImportError:
        from .logic import unauth_access_rollup as _get_rollup

router = APIRouter(prefix="/api", tags=["unauth-access"])


class StateCount(BaseModel):
    state: str
    count: int


class SourceCount(BaseModel):
    source: str
    count: int


class RiskTierCount(BaseModel):
    risk_tier: str
    count: int


class TopServer(BaseModel):
    server_id: str
    name: str
    risk_tier: str
    source: str
    updated_at: str


class UnauthAccessRollupResponse(BaseModel):
    total_rows: int
    servers_affected: int
    by_state: list[StateCount]
    by_source: list[SourceCount]
    by_risk_tier: list[RiskTierCount]
    top_servers: list[TopServer]


@router.get(
    "/unauth-access/rollup",
    response_model=UnauthAccessRollupResponse,
)
def get_unauth_access_rollup(
    db: Session = Depends(get_session),
    source: str | None = None,
) -> UnauthAccessRollupResponse:
    return UnauthAccessRollupResponse.model_validate(_get_rollup(db, source=source))
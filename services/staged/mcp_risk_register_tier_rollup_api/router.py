"""HTTP router for the MCP risk-register tier rollup API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import risk_register_tier_rollup

router = APIRouter(prefix="/api", tags=["risk-register"])


class RiskTierCount(BaseModel):
    risk_tier: str
    count: int


class TopServer(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None
    entries: int


class RiskRegisterRollupResponse(BaseModel):
    days: int
    by_tier: list[RiskTierCount]
    distinct_servers: int
    recomputed_last_n_days: int
    top_servers: list[TopServer]
    total_rows: int


@router.get(
    "/risk-register/rollup",
    response_model=RiskRegisterRollupResponse,
)
def get_risk_register_rollup(
    days: int = 30,
    db: Session = Depends(get_session),
) -> RiskRegisterRollupResponse:
    rollup = risk_register_tier_rollup(db, days)
    return RiskRegisterRollupResponse.model_validate(rollup)
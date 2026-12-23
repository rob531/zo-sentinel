"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_highest_risk_servers

router = APIRouter(prefix="/api", tags=["axis_pcritical_high_risk_servers"])


class ServerInfo(BaseModel):
    server_id: str
    name: Optional[str] = None
    risk_tier: Optional[str] = None
    p_critical: float
    p_top: float
    p_danger: float
    escalated: bool
    escalated_to: Optional[str] = None
    decision_rule_version: Optional[str] = None
    model_version: Optional[str] = None
    scored_at: Optional[str] = None


class HighestRiskResponse(BaseModel):
    count: int
    servers: List[ServerInfo]


@router.get("/scores/highest-risk", response_model=HighestRiskResponse)
def get_highest_risk(
    limit: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_session),
) -> HighestRiskResponse:
    """
    Return the servers flagged as CRITICAL on the overall_risk axis,
    ordered by model certainty.
    """
    servers = get_highest_risk_servers(db, limit)
    return HighestRiskResponse(count=len(servers), servers=servers)
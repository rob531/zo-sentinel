"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import List, Optional, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

# The logic module provides a function that returns the full risk matrix
# dictionary matching the response schema defined below.
from .logic import risk_matrix

router = APIRouter(prefix="/api", tags=["unauth_access_risk_matrix"])


class Row(BaseModel):
    server_id: str
    name: Optional[str] = None
    unauth_access: str
    source: Optional[str] = None
    url: Optional[str] = None
    updated_at: Optional[str] = None
    overall_p_top: Optional[float] = None
    risk_tier: Optional[str] = None
    tier_derived: bool


class ByTier(BaseModel):
    critical: int
    high: int
    medium: int
    low: int
    info: int
    unscored: int


class RiskMatrixResponse(BaseModel):
    count: int
    unauth_total: int
    scored_total: int
    rows: List[Row]
    by_tier: ByTier


@router.get("/unauth/risk-matrix", response_model=RiskMatrixResponse)
def get_unauth_risk_matrix(db: Session = Depends(get_session)) -> RiskMatrixResponse:
    """Return the unauthenticated‑access risk matrix."""
    matrix_dict: Dict = risk_matrix(db)
    return RiskMatrixResponse(**matrix_dict)
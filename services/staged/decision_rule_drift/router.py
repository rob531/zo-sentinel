"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import decision_rule_drift

router = APIRouter(prefix="/api/scoring", tags=["decision_rule_drift"])


class AxisInfo(BaseModel):
    labels: List[str]
    label_index_by_label: Dict[str, int]
    rows: int


class VersionInfo(BaseModel):
    decision_rule_version: str
    model_version: str
    rows: int
    last_scored_at: Optional[datetime]
    axes: Dict[str, AxisInfo]


class DecisionRuleDriftResponse(BaseModel):
    days: int
    versions: List[VersionInfo]


@router.get(
    "/decision-rule-drift",
    response_model=DecisionRuleDriftResponse,
    summary="Decision rule drift summary",
)
def get_decision_rule_drift(
    days: int = Query(30, ge=1, description="Number of days to look back"),
    db: Session = Depends(get_session),
) -> DecisionRuleDriftResponse:
    """Delegate to the business logic and return a typed response."""
    payload = decision_rule_drift(db, days)
    return DecisionRuleDriftResponse(**payload)
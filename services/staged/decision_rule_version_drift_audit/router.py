"""HTTP surface for the decision-rule version drift audit."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import rule_version_drift_audit

router = APIRouter(prefix="/api", tags=["decision-rule-version-drift-audit"])


class RuleVersionSummary(BaseModel):
    decision_rule_version: str
    rows: int
    servers: int
    latest_scored_at: str | None = None
    oldest_scored_at: str | None = None


class ModelVersionSummary(BaseModel):
    model_version: str
    rows: int
    servers: int


class RuleVersionDriftResponse(BaseModel):
    distinct_rule_versions: int
    distinct_model_versions: int
    by_rule_version: list[RuleVersionSummary]
    by_model_version: list[ModelVersionSummary]
    current_rule_version: str | None = None
    stale_score_count: int
    days: int


@router.get("/scores/rule-version-drift", response_model=RuleVersionDriftResponse)
def get_rule_version_drift(
    db: Session = Depends(get_session),
    days: int = Query(90, ge=1, le=365),
) -> RuleVersionDriftResponse:
    payload = rule_version_drift_audit(db, days=days)
    return RuleVersionDriftResponse(**payload)
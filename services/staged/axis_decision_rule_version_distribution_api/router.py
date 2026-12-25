"""HTTP surface for decision-rule-version distribution reporting."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import decision_rule_version_distribution

router = APIRouter(prefix="/api", tags=["axis-scores"])


class DecisionRuleVersionRule(BaseModel):
    decision_rule_version: str
    servers: int
    scores: int
    first_scored_at: Optional[str]
    last_scored_at: Optional[str]


class DecisionRuleVersionDistributionResponse(BaseModel):
    total_rules: int
    rules: list[DecisionRuleVersionRule]


@router.get(
    "/axis-scores/decision-rule-version-distribution",
    response_model=DecisionRuleVersionDistributionResponse,
)
def get_decision_rule_version_distribution(
    db: Session = Depends(get_session),
) -> DecisionRuleVersionDistributionResponse:
    return decision_rule_version_distribution(db)
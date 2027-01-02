"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import compute_decision_rule_version_rollup

router = APIRouter(prefix="/api/axis-scores", tags=["axis-scores"])


class DecisionRuleVersionRollupRow(BaseModel):
    decision_rule_version: str
    row_count: int
    server_count: int
    axis_count: int
    min_scored_at: str | None
    max_scored_at: str | None


class DecisionRuleVersionRollupResponse(BaseModel):
    decision_rule_versions: list[DecisionRuleVersionRollupRow]


@router.get(
    "/decision-rule-versions",
    response_model=DecisionRuleVersionRollupResponse,
)
def get_decision_rule_version_rollup(
    db: Session = Depends(get_session),
) -> DecisionRuleVersionRollupResponse:
    rows = compute_decision_rule_version_rollup(db)
    return DecisionRuleVersionRollupResponse(decision_rule_versions=rows)
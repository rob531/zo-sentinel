"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the identity rule coverage endpoint. The route injects
the real application session and delegates aggregation to logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import rule_coverage

router = APIRouter(prefix="/api", tags=["identity"])


class RuleCoverageItem(BaseModel):
    rule: str
    identity_class: str
    rows: int
    canonical_servers: int


class RuleCoverageResponse(BaseModel):
    total_rows: int
    rules: list[RuleCoverageItem]


@router.get("/identity/rule-coverage", response_model=RuleCoverageResponse)
def get_rule_coverage(db: Session = Depends(get_session)) -> RuleCoverageResponse:
    coverage = rule_coverage(db)
    rules = sorted(coverage["rules"], key=lambda item: item["rows"], reverse=True)
    return RuleCoverageResponse(total_rows=coverage["total_rows"], rules=rules)
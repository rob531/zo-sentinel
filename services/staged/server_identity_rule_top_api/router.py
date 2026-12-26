"""router.py -- the service's HTTP surface (one concern, one file)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import server_identity_rule_top

router = APIRouter(prefix="/api", tags=["server-identity"])


class RuleTopRow(BaseModel):
    rule: str
    count: int
    distinct_canonical_ids: int


class RuleTopResponse(BaseModel):
    limit: int
    rows: list[RuleTopRow]


@router.get("/identity/rule-top", response_model=RuleTopResponse)
def get_rule_top(
    db: Session = Depends(get_session),
    limit: int = Query(default=10, ge=1, le=1000),
) -> RuleTopResponse:
    rows = server_identity_rule_top(db, limit)
    return RuleTopResponse(
        limit=limit,
        rows=[RuleTopRow(**row) for row in rows],
    )
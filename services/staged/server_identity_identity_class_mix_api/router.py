"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine generation and mounting. The endpoint uses the
application SQLAlchemy session and delegates identity aggregation to logic.py.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import identity_class_mix

router = APIRouter(prefix="/api/server-identity", tags=["server-identity"])


class IdentityClassMixItem(BaseModel):
    identity_class: str
    count: int
    distinct_servers: int
    distinct_identity_keys: int


class IdentityRuleCount(BaseModel):
    rule: str
    count: int


class IdentityClassMixResponse(BaseModel):
    days: int
    rule_filter: str | None
    classes: list[IdentityClassMixItem]
    rules: list[IdentityRuleCount]
    generated_at: datetime


@router.get("/identity-class-mix", response_model=IdentityClassMixResponse)
def get_identity_class_mix(
    db: Session = Depends(get_session),
    days: int = 30,
    rule: str | None = None,
) -> IdentityClassMixResponse:
    return identity_class_mix(db, days=days, rule=rule)
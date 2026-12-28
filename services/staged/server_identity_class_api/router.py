"""HTTP surface for server identity class reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import identity_class_summary

router = APIRouter(prefix="/api/identity", tags=["identity"])


class IdentityClassResponse(BaseModel):
    identity_class: str
    rows: int
    distinct_servers: int
    distinct_canonical_ids: int
    share: float
    registry_present: int


class IdentityRuleResponse(BaseModel):
    rule: str
    rows: int


class IdentityClassesResponse(BaseModel):
    generated_at: str
    total_identity_rows: int
    distinct_servers: int
    classes: list[IdentityClassResponse]
    rules: list[IdentityRuleResponse]


@router.get("/classes", response_model=IdentityClassesResponse)
def get_identity_classes(db: Session = Depends(get_session)) -> IdentityClassesResponse:
    return IdentityClassesResponse(**identity_class_summary(db))
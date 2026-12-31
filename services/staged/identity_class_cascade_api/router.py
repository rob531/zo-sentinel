"""HTTP surface for identity class cascade reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import identity_class_cascade

router = APIRouter(prefix="/api", tags=["identity"])


class IdentityClassCascade(BaseModel):
    identity_class: str
    member_count: int
    canonical_targets: int
    aliased_count: int


class IdentityClassCascadeResponse(BaseModel):
    classes: list[IdentityClassCascade]
    total_members: int
    total_targets: int


@router.get(
    "/identity/class-cascade",
    response_model=IdentityClassCascadeResponse,
)
def get_identity_class_cascade(
    db: Session = Depends(get_session),
) -> IdentityClassCascadeResponse:
    return IdentityClassCascadeResponse(**identity_class_cascade(db))
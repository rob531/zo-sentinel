"""HTTP surface for identity reassignment reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_reassignment_summary

router = APIRouter(prefix="/api", tags=["identity"])


class IdentityClassReassignment(BaseModel):
    identity_class: str
    reassigned_count: int
    sample_server_ids: list[str]
    oldest_updated_at: datetime | None
    newest_updated_at: datetime | None


class IdentityReassignmentResponse(BaseModel):
    total_reassigned: int
    by_identity_class: list[IdentityClassReassignment]
    generated_at: datetime


@router.get(
    "/identity/reassignments",
    response_model=IdentityReassignmentResponse,
)
def get_identity_reassignments(
    db: Session = Depends(get_session),
) -> IdentityReassignmentResponse:
    return IdentityReassignmentResponse.model_validate(
        get_reassignment_summary(db)
    )
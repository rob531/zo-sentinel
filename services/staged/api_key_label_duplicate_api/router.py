"""HTTP surface for the API key label duplicate report."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_duplicate_labels

router = APIRouter(prefix="/api", tags=["api-keys"])


class DuplicateGroupResponse(BaseModel):
    org_id: int
    label: str
    key_count: int
    oldest_created_at: datetime
    newest_created_at: datetime


class DuplicateLabelsResponse(BaseModel):
    total_keys: int
    org_count: int
    duplicate_groups: list[DuplicateGroupResponse]
    duplicate_key_total: int


@router.get(
    "/api-keys/label-duplicates",
    response_model=DuplicateLabelsResponse,
)
def get_api_key_label_duplicates(
    db: Session = Depends(get_session),
) -> DuplicateLabelsResponse:
    report = get_duplicate_labels(db)
    return DuplicateLabelsResponse(**report)
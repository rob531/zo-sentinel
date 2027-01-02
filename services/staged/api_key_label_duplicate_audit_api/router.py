"""HTTP surface for auditing duplicate API key labels."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import audit_label_duplicates

router = APIRouter(prefix="/api", tags=["api_key_label_duplicate_audit_api"])


class LabelDuplicateGroup(BaseModel):
    org_id: str
    label: str
    count: int
    key_ids: list[str]
    oldest_created_at: datetime
    newest_created_at: datetime


class LabelDuplicateAuditResponse(BaseModel):
    org_id: str | None
    groups: list[LabelDuplicateGroup]
    group_count: int
    total_duplicates: int


@router.get(
    "/api-keys/label-duplicates",
    response_model=LabelDuplicateAuditResponse,
)
def get_label_duplicates(
    org_id: str | None = None,
    db: Session = Depends(get_session),
) -> LabelDuplicateAuditResponse:
    result = audit_label_duplicates(db, org_id=org_id)
    return LabelDuplicateAuditResponse(**result)
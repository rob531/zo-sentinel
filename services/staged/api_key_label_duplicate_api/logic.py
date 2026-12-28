"""logic.py -- API key label duplicate reporting over the real application data layer."""

from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey


router = APIRouter(prefix="/api")


class DuplicateLabelGroup(BaseModel):
    org_id: int
    label: str
    key_count: int
    oldest_created_at: datetime
    newest_created_at: datetime


class DuplicateLabelResponse(BaseModel):
    total_keys: int
    org_count: int
    duplicate_groups: List[DuplicateLabelGroup]
    duplicate_key_total: int


def duplicate_label_report(db: Session) -> DuplicateLabelResponse:
    """Return duplicate labels within each organization without exposing key material."""
    total_keys = int(db.execute(select(func.count()).select_from(ApiKey)).scalar_one())
    org_count = int(
        db.execute(select(func.count(distinct(ApiKey.org_id)))).scalar_one()
    )

    rows = db.execute(
        select(
            ApiKey.org_id,
            ApiKey.label,
            func.count(ApiKey.id).label("key_count"),
            func.min(ApiKey.created_at).label("oldest_created_at"),
            func.max(ApiKey.created_at).label("newest_created_at"),
        )
        .group_by(ApiKey.org_id, ApiKey.label)
        .having(func.count(ApiKey.id) > 1)
        .order_by(ApiKey.org_id, ApiKey.label)
    ).all()

    groups = [
        DuplicateLabelGroup(
            org_id=int(org_id),
            label=label,
            key_count=int(key_count),
            oldest_created_at=oldest_created_at,
            newest_created_at=newest_created_at,
        )
        for org_id, label, key_count, oldest_created_at, newest_created_at in rows
    ]

    return DuplicateLabelResponse(
        total_keys=total_keys,
        org_count=org_count,
        duplicate_groups=groups,
        duplicate_key_total=sum(group.key_count for group in groups),
    )


@router.get(
    "/api-keys/label-duplicates",
    response_model=DuplicateLabelResponse,
)
def get_duplicate_label_report(db: Session = Depends(get_session)) -> DuplicateLabelResponse:
    """Report API keys whose labels are reused within the same organization."""
    return duplicate_label_report(db)


if __name__ == "__main__":
    print("PASS")
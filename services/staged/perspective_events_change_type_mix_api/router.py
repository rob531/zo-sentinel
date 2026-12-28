"""HTTP surface for perspective event change-type mix analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import change_type_mix

router = APIRouter(
    prefix="/api/perspectives/events",
    tags=["perspective-events"],
)


class ChangeTypeMixEntry(BaseModel):
    change_type: str
    count: int
    tier_changed: int
    unseen: int
    latest_created_at: str | None


class ChangeTypeMixResponse(BaseModel):
    total: int
    change_types: list[ChangeTypeMixEntry]


@router.get("/change-type-mix", response_model=ChangeTypeMixResponse)
def get_change_type_mix(db: Session = Depends(get_session)) -> ChangeTypeMixResponse:
    entries = change_type_mix(db)
    return ChangeTypeMixResponse(
        total=sum(entry["count"] for entry in entries),
        change_types=entries,
    )
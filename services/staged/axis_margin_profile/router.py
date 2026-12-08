"""HTTP surface for the axis margin profile service."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import margin_profile

router = APIRouter(prefix="/api/axis", tags=["axis"])


class MarginBucket(BaseModel):
    bucket: str
    count: int


class MarginProfileResponse(BaseModel):
    axis: str
    total: int
    buckets: list[MarginBucket]
    escalated: int
    low_confidence: int
    generated_at: datetime


@router.get("/margin-profile", response_model=MarginProfileResponse)
def get_margin_profile(
    axis: str = Query(default="auth_strength", min_length=1),
    db: Session = Depends(get_session),
) -> MarginProfileResponse:
    """Return the latest server margin distribution for an axis."""
    profile = margin_profile(db, axis)
    return MarginProfileResponse(
        axis=profile["axis"],
        total=profile["total"],
        buckets=[
            MarginBucket(bucket=bucket["bucket"], count=bucket["count"])
            for bucket in profile["buckets"]
        ],
        escalated=profile["escalated"],
        low_confidence=profile["low_confidence"],
        generated_at=profile["generated_at"],
    )
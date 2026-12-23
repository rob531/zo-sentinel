"""HTTP surface for freshness payload key cardinality."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import payload_key_cardinality

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfacePayloadKeys(BaseModel):
    surface: str
    key_count: int
    keys: list[str]
    computed_at: datetime
    compute_seconds: float | None


class PayloadKeyFrequency(BaseModel):
    key: str
    surface_count: int


class PayloadKeyCardinalityResponse(BaseModel):
    surfaces: list[SurfacePayloadKeys]
    distinct_key_count: int
    key_frequency: list[PayloadKeyFrequency]


@router.get("/payload-keys", response_model=PayloadKeyCardinalityResponse)
def get_payload_key_cardinality(
    db: Session = Depends(get_session),
) -> PayloadKeyCardinalityResponse:
    result = payload_key_cardinality(db)
    return PayloadKeyCardinalityResponse(**result)
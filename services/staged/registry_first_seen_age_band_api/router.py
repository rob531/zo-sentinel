"""HTTP surface for the registry first-seen age-band service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import first_seen_age_band

router = APIRouter(prefix="/api", tags=["registry"])


class AgeBand(BaseModel):
    band: str
    count: int
    pct: float


class FirstSeenAgeBandResponse(BaseModel):
    total: int
    bands: list[AgeBand]
    stale: int


@router.get(
    "/registry/first-seen-age-band",
    response_model=FirstSeenAgeBandResponse,
    status_code=200,
)
def get_first_seen_age_band(
    days: int = Query(default=365, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> FirstSeenAgeBandResponse:
    result = first_seen_age_band(db, days=days)
    return FirstSeenAgeBandResponse(**result)
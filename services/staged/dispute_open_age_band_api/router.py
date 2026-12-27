"""HTTP surface for dispute open-age band reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_dispute_open_age_band

router = APIRouter(prefix="/api", tags=["dispute_open_age_band_api"])


class AgeBandCount(BaseModel):
    band: str
    count: int


class StatusCount(BaseModel):
    status: str
    count: int


class ReasonCategoryCount(BaseModel):
    reason_category: str
    count: int


class OpenAgeBandResponse(BaseModel):
    bands: list[AgeBandCount]
    total_open: int
    by_status: list[StatusCount]
    by_reason_category: list[ReasonCategoryCount]
    oldest_open_age_days: float | None


@router.get("/disputes/open-age-band", response_model=OpenAgeBandResponse)
def get_open_age_band(db: Session = Depends(get_session)) -> OpenAgeBandResponse:
    summary = get_dispute_open_age_band(db)
    return OpenAgeBandResponse(**summary)
"""HTTP surface for vulnerability-link age-band analytics."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

from .logic import get_age_band_summary

router = APIRouter(prefix="/api", tags=["vuln"])


class AgeBand(BaseModel):
    band: str
    lower_days: int
    upper_days: int | None
    count: int
    share_pct: float


class AgeBandResponse(BaseModel):
    days: int
    total_links: int
    bands: list[AgeBand]
    generated_at: datetime


@router.get("/vuln/links/age-bands", response_model=AgeBandResponse)
def get_age_bands(
    days: int = Query(90, ge=1, le=365),
    db: Session = Depends(get_session),
) -> AgeBandResponse:
    return get_age_band_summary(db, days)
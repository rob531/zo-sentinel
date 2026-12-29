"""HTTP surface for unauthenticated-access source-band reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_band_histogram

router = APIRouter(prefix="/api", tags=["unauth-access"])


class SourceBand(BaseModel):
    band: str
    source_count: int
    row_count: int


class SourceBandResponse(BaseModel):
    total_sources: int
    total_rows: int
    bands: list[SourceBand]


@router.get(
    "/unauth-access/source-band",
    response_model=SourceBandResponse,
)
def get_source_band(db: Session = Depends(get_session)) -> SourceBandResponse:
    result = source_band_histogram(db)
    return SourceBandResponse(
        total_sources=result["total_sources"],
        total_rows=result["total_rows"],
        bands=[SourceBand(**band) for band in result["bands"]],
    )
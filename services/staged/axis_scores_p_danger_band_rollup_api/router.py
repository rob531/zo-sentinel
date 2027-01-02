"""HTTP surface for the p-danger band rollup service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import p_danger_band_rollup

router = APIRouter(prefix="/api", tags=["axis-scores"])


class BandCountResponse(BaseModel):
    band: str
    count: int


class AxisBandCountResponse(BaseModel):
    axis_name: str
    band: str
    count: int


class DangerBandRollupResponse(BaseModel):
    total: int
    bands: list[BandCountResponse]
    by_axis: list[AxisBandCountResponse]


@router.get(
    "/axis-scores/p-danger-band-rollup",
    response_model=DangerBandRollupResponse,
)
def get_p_danger_band_rollup(
    db: Session = Depends(get_session),
) -> DangerBandRollupResponse:
    result = p_danger_band_rollup(db)
    return DangerBandRollupResponse(
        total=result["total"],
        bands=[BandCountResponse(**band) for band in result["bands"]],
        by_axis=[AxisBandCountResponse(**axis) for axis in result["by_axis"]],
    )
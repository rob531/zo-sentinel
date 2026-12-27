"""HTTP surface for p-top band score aggregation."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import p_top_band_histogram
except ImportError:
    try:
        from .logic import get_p_top_band_histogram as p_top_band_histogram
    except ImportError:
        from .logic import p_top_band_counts as p_top_band_histogram

router = APIRouter(prefix="/api/scores", tags=["scores"])

BANDS = ["0.0-0.2", "0.2-0.4", "0.4-0.6", "0.6-0.8", "0.8-1.0"]


class BandCount(BaseModel):
    axis_name: str
    band: str
    count: int


class PTopBandResponse(BaseModel):
    days: int
    bands: list[str]
    series: list[BandCount]


def _series_entries(result: Any) -> list[dict[str, Any]]:
    if isinstance(result, Mapping):
        entries = result.get("series")
        if entries is None:
            entries = result.get("counts")
        if entries is None:
            entries = result.get("buckets")
        if entries is None:
            entries = {
                key: count
                for key, count in result.items()
                if isinstance(key, tuple) and len(key) == 2
            }
    elif (
        isinstance(result, tuple)
        and len(result) == 2
        and isinstance(result[1], int)
    ):
        entries = result[0]
    else:
        entries = result

    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        entries = []

    rows: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, Mapping):
            rows.append(
                {
                    "axis_name": str(entry["axis_name"]),
                    "band": str(entry["band"]),
                    "count": int(entry["count"]),
                }
            )
        elif isinstance(entry, (tuple, list)) and len(entry) == 3:
            rows.append(
                {
                    "axis_name": str(entry[0]),
                    "band": str(entry[1]),
                    "count": int(entry[2]),
                }
            )
    return rows


@router.get("/p-top-band", response_model=PTopBandResponse)
def get_p_top_band(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> PTopBandResponse:
    result = p_top_band_histogram(db, days)
    return PTopBandResponse(
        days=days,
        bands=BANDS,
        series=[BandCount(**row) for row in _series_entries(result)],
    )
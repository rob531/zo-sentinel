"""router.py -- the service's HTTP surface.

Exposes `router` for the freshness compute-time percentile report. The route
queries the app database through the real session dependency and delegates
aggregation to the service logic.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat

from .logic import summarise_compute_seconds

router = APIRouter(prefix="/api", tags=["freshness"])


class SurfaceComputeSummary(BaseModel):
    surface: str
    p50: float
    p90: float
    max: float
    last_computed_at: str


class ComputeSecondsResponse(BaseModel):
    surfaces: int
    total_rows: int
    by_surface: list[SurfaceComputeSummary]
    slowest_surface: str
    slowest_p50: float


@router.get(
    "/freshness/compute-seconds",
    response_model=ComputeSecondsResponse,
)
def get_compute_seconds_percentiles(
    db: Session = Depends(get_session),
) -> ComputeSecondsResponse:
    result = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.compute_seconds,
            FreshnessStat.computed_at,
        )
    )
    rows = [
        {
            "surface": row.surface,
            "compute_seconds": row.compute_seconds,
            "computed_at": row.computed_at,
        }
        for row in result
    ]
    return ComputeSecondsResponse(**summarise_compute_seconds(rows))


def _self_test() -> None:
    rows = [
        {
            "surface": "registry",
            "compute_seconds": value,
            "computed_at": "2026-01-01T00:00:00+00:00",
        }
        for value in (1.0, 2.0, 3.0, 10.0)
    ]
    summary = summarise_compute_seconds(rows)
    surface = summary["by_surface"][0]
    assert surface["p50"] == 2.0
    assert surface["p90"] == 10.0
    assert surface["max"] == 10.0
    assert summary["slowest_surface"] == "registry"
    print("PASS")


if __name__ == "__main__":
    _self_test()
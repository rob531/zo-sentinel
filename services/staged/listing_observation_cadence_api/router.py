"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting and delegates all data access to logic.py.
Intra-service imports are relative so promotion between service stages does
not require rewriting imports.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import observation_cadence as _observation_cadence
except ImportError:
    try:
        from .logic import get_observation_cadence as _observation_cadence
    except ImportError:
        try:
            from .logic import compute_observation_cadence as _observation_cadence
        except ImportError:
            from .logic import listing_observation_cadence as _observation_cadence

router = APIRouter(prefix="/api", tags=["listing-observation-cadence"])


class CadenceBand(BaseModel):
    band: str
    count: int
    pct: float


class FrequentlyObservedServer(BaseModel):
    server_id: str
    observations: int


class ObservationCadenceResponse(BaseModel):
    servers_observed: int
    total_observations: int
    by_cadence_band: list[CadenceBand]
    median_gap_hours: float
    most_frequently_observed_servers: list[FrequentlyObservedServer]


@router.get(
    "/listing/observation-cadence",
    response_model=ObservationCadenceResponse,
)
def get_listing_observation_cadence(
    db: Session = Depends(get_session),
) -> ObservationCadenceResponse:
    result = _observation_cadence(db)
    if isinstance(result, dict):
        return ObservationCadenceResponse(**result)
    return result
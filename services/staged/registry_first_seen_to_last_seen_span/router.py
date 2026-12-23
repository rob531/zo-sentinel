"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import observation_span

router = APIRouter(
    prefix="/api/registry",
    tags=["registry"],
)


class ObservationSpanBucket(BaseModel):
    bucket: str
    servers: int


class LongestObservedServer(BaseModel):
    server_id: str
    name: str
    span_days: float


class ObservationSpanResponse(BaseModel):
    bucket_days: int
    buckets: list[ObservationSpanBucket]
    median_span_days: float | None = None
    p90_span_days: float | None = None
    longest: list[LongestObservedServer]
    unobserved: int = 0


@router.get("/observation-span", response_model=ObservationSpanResponse)
def get_observation_span(
    db: Session = Depends(get_session),
    bucket_days: int = 30,
) -> ObservationSpanResponse:
    result = observation_span(db, bucket_days=bucket_days)
    return ObservationSpanResponse(**result)
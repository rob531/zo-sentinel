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

from .logic import get_status_outcomes

router = APIRouter(prefix="/api", tags=["handshake-status-outcomes"])


class StatusOutcome(BaseModel):
    status: int
    readings: int
    servers: int


class SourceReading(BaseModel):
    source: str
    readings: int


class StatusOutcomesResponse(BaseModel):
    total_readings: int
    by_init_status: list[StatusOutcome]
    by_tools_status: list[StatusOutcome]
    sources: list[SourceReading]


@router.get(
    "/handshake/status-outcomes",
    response_model=StatusOutcomesResponse,
)
def handshake_status_outcomes(
    registry_source: str | None = None,
    db: Session = Depends(get_session),
) -> StatusOutcomesResponse:
    return StatusOutcomesResponse(
        **get_status_outcomes(db, registry_source=registry_source)
    )
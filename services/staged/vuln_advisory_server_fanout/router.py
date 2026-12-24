"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the advisory fan-out endpoint and delegates data access
to the service's logic module.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink

from .logic import advisory_fanout

router = APIRouter(prefix="/api/vuln", tags=["vuln-advisory-fanout"])


class AdvisoryFanout(BaseModel):
    advisory_id: str
    severity: str
    package: str
    feed: str
    servers: int
    max_match_confidence: float


class TopServer(BaseModel):
    server_id: str
    advisories: int
    max_severity: str


class AdvisoryFanoutTotals(BaseModel):
    advisories: int
    servers: int
    links: int


class AdvisoryFanoutResponse(BaseModel):
    advisories: list[AdvisoryFanout]
    top_servers: list[TopServer]
    totals: AdvisoryFanoutTotals
    generated_at: datetime


@router.get("/advisory-fanout", response_model=AdvisoryFanoutResponse)
def get_advisory_fanout(
    db: Session = Depends(get_session),
) -> AdvisoryFanoutResponse:
    return AdvisoryFanoutResponse(**advisory_fanout(db))
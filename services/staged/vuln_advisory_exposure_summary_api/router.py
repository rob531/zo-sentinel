"""HTTP surface for vulnerability advisory exposure summaries."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import exposure_summary

router = APIRouter(prefix="/api", tags=["vulnerability-advisory-exposure"])


class SeverityExposure(BaseModel):
    servers: int
    advisories: int


class EcosystemExposure(BaseModel):
    ecosystem: str
    servers: int
    advisories: int


class TopAdvisory(BaseModel):
    advisory_id: str
    severity: str
    package: str | None = None
    ecosystem: str | None = None
    summary: str | None = None
    source_url: str
    linked_servers: int
    latest_linked_at: str


class ExposureSummaryResponse(BaseModel):
    total_linked_servers: int
    total_advisories: int
    by_severity: dict[str, SeverityExposure]
    by_ecosystem: list[EcosystemExposure]
    top_advisories: list[TopAdvisory]


@router.get(
    "/vuln/exposure/summary",
    response_model=ExposureSummaryResponse,
)
def get_exposure_summary(
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"] | None = Query(
        default=None
    ),
    limit: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_session),
) -> ExposureSummaryResponse:
    return ExposureSummaryResponse(
        **exposure_summary(db, severity=severity, limit=limit)
    )
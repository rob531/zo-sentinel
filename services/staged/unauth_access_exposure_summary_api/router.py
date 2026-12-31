"""HTTP surface for the unauthenticated access exposure summary service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import exposure_summary

router = APIRouter(prefix="/api", tags=["unauth-access"])


class ExposureGroup(BaseModel):
    unauth_access: str
    source: str
    servers: int
    hosts: int
    latest_updated_at: str


class ExposureSummaryResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    groups: list[ExposureGroup]
    exposed_server_count: int


@router.get(
    "/unauth-access/exposure-summary",
    response_model=ExposureSummaryResponse,
)
def get_exposure_summary(db: Session = Depends(get_session)) -> ExposureSummaryResponse:
    return ExposureSummaryResponse(**exposure_summary(db))
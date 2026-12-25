"""HTTP surface for unauthenticated MCP source-feed profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_profile

router = APIRouter(prefix="/api", tags=["unauth-access-source-profile"])


class SourceProfileEntry(BaseModel):
    source: str
    unauth_access: str
    servers: int
    urls: int


class SourceProfileResponse(BaseModel):
    total_servers: int
    by_source: list[SourceProfileEntry]
    by_risk_tier: dict[str, int]
    median_age_days: float


@router.get(
    "/unauth-access/source-profile",
    response_model=SourceProfileResponse,
)
def get_source_profile(db: Session = Depends(get_session)) -> SourceProfileResponse:
    profile = source_profile(db)
    return SourceProfileResponse(
        total_servers=profile["total_servers"],
        by_source=profile["by_source"],
        by_risk_tier=profile["by_risk_tier"],
        median_age_days=profile["median_age_days"],
    )
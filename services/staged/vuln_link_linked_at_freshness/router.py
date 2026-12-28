"""HTTP surface for CVE-to-MCP advisory link freshness."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_freshness as get_freshness_data

router = APIRouter(prefix="/api/vuln-links", tags=["vuln-links"])


class FreshnessBucket(BaseModel):
    bucket: str
    link_count: int


class RegistrySourceFreshness(BaseModel):
    registry_source: str
    recent_link_count: int
    total_link_count: int


class LinkFreshnessResponse(BaseModel):
    generated_at: datetime
    buckets: list[FreshnessBucket]
    by_source: list[RegistrySourceFreshness]


@router.get("/freshness", response_model=LinkFreshnessResponse)
def get_link_freshness(db: Session = Depends(get_session)) -> LinkFreshnessResponse:
    return get_freshness_data(db)
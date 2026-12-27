"""HTTP surface for the MCP server registry source mix service."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import registry_source_mix

router = APIRouter(prefix="/api", tags=["mcp-server-registry"])


class RegistrySourceBucket(BaseModel):
    registry_source: str | None
    count: int
    share_pct: float
    median_first_seen_age_days: float | None


class RegistrySourceMixResponse(BaseModel):
    total_servers: int
    sources: list[RegistrySourceBucket]
    generated_at: datetime


@router.get("/registry/sources/mix", response_model=RegistrySourceMixResponse)
def get_registry_source_mix(
    db: Session = Depends(get_session),
    limit: int = Query(50, ge=1),
    include_empty: bool = Query(False),
) -> RegistrySourceMixResponse:
    return RegistrySourceMixResponse(
        **registry_source_mix(
            db,
            limit=limit,
            include_empty=include_empty,
        )
    )
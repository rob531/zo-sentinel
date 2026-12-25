"""HTTP surface for profiling discovery-source tool snapshot provenance."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import profile_tool_snapshot_sources

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["tool-snapshot-source-profile"],
)


class SourceProfileBucket(BaseModel):
    source: str
    snapshot_count: int
    tool_count: int
    server_count: int
    last_observed: str


class SourceProfileResponse(BaseModel):
    total_snapshots: int
    distinct_tools: int
    distinct_servers: int
    by_source: list[SourceProfileBucket]


@router.get("/source-profile", response_model=SourceProfileResponse)
def get_source_profile(
    db: Session = Depends(get_session),
    source: str | None = None,
    days: int = 30,
) -> SourceProfileResponse:
    profile = profile_tool_snapshot_sources(db, source=source, days=days)
    return SourceProfileResponse(**profile)


@router.get("/source-profile/{source}", response_model=SourceProfileResponse)
def get_source_profile_by_source(
    source: str,
    db: Session = Depends(get_session),
    days: int = 30,
) -> SourceProfileResponse:
    profile = profile_tool_snapshot_sources(db, source=source, days=days)
    return SourceProfileResponse(**profile)
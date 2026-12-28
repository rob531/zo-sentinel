"""HTTP surface for tool snapshot source-mix reporting."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import source_mix

router = APIRouter(prefix="/api/tool-snapshot", tags=["tool-snapshot"])


class SourceMixEntry(BaseModel):
    source: str | None
    rows: int
    server_count: int
    share_pct: float


class SourceMixResponse(BaseModel):
    days: int
    total_rows: int
    sources: list[SourceMixEntry]


@router.get("/source-mix", response_model=SourceMixResponse)
def get_source_mix(
    db: Session = Depends(get_session),
    days: int = Query(default=30, ge=1),
    source: str | None = Query(default=None),
) -> SourceMixResponse:
    result = source_mix(db, days=days, source=source)
    return SourceMixResponse(**result)
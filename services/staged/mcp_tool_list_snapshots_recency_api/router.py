"""HTTP surface for MCP tool-list snapshot recency reporting."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import recency_report

router = APIRouter(prefix="/api/mcp/tool-snapshots", tags=["mcp", "tool-snapshots"])


class SourceRecency(BaseModel):
    source: str
    total: int
    distinct_servers: int
    buckets: dict[str, int]


class RecencyResponse(BaseModel):
    days: int
    buckets: list[str]
    by_source: list[SourceRecency]
    total_rows: int
    distinct_servers: int
    as_of: datetime


@router.get("/recency", response_model=RecencyResponse)
def get_recency(
    days: int = Query(default=30),
    source: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> RecencyResponse:
    return RecencyResponse(**recency_report(db, days=days, source=source))
"""HTTP surface for MCP tool-list snapshot read-date coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import snapshot_read_date_span

router = APIRouter(prefix="/api/tools", tags=["tools"])


class PerReadDate(BaseModel):
    read_date: str
    rows: int
    servers: int
    tools: int


class SnapshotReadDateSpanResponse(BaseModel):
    days: int
    distinct_read_dates: int
    first_read_date: str | None
    last_read_date: str | None
    span_days: int | None
    per_date: list[PerReadDate]


@router.get(
    "/snapshot-read-date-span",
    response_model=SnapshotReadDateSpanResponse,
)
def get_snapshot_read_date_span(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> SnapshotReadDateSpanResponse:
    result = snapshot_read_date_span(db, days=days)
    return SnapshotReadDateSpanResponse(**result)
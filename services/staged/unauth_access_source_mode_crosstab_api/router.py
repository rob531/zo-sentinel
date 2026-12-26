"""HTTP surface for the unauthenticated-access source/mode cross-tabulation."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_mode_crosstab

router = APIRouter(prefix="/api", tags=["unauth-access"])


class SourceCountResponse(BaseModel):
    source: str
    rows: int


class UnauthAccessModeResponse(BaseModel):
    unauth_access: str
    rows: int
    sources: list[SourceCountResponse]


class SourceModeCrosstabResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    modes: list[UnauthAccessModeResponse]
    top_sources: list[SourceCountResponse]
    updated_at_max: datetime | None


@router.get(
    "/unauth-access/source-mode-crosstab",
    response_model=SourceModeCrosstabResponse,
)
def get_source_mode_crosstab(
    db: Session = Depends(get_session),
    source: str | None = Query(default=None),
) -> SourceModeCrosstabResponse:
    return source_mode_crosstab(db, source=source)
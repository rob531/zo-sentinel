"""HTTP surface for tool snapshot title-presence metrics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import title_presence_summary

router = APIRouter(
    prefix="/api",
    tags=["tool_snapshot_title_presence_api"],
)


class SourceBreakdown(BaseModel):
    source: str
    total: int
    with_title: int


class TitlePresenceResponse(BaseModel):
    total: int
    with_title: int
    with_description: int
    with_neither: int
    title_pct: float
    description_pct: float
    by_source: list[SourceBreakdown]


@router.get(
    "/tools/title-presence",
    response_model=TitlePresenceResponse,
)
def get_title_presence(
    db: Session = Depends(get_session),
) -> TitlePresenceResponse:
    return TitlePresenceResponse(**title_presence_summary(db))
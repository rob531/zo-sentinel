"""HTTP surface for MCP registry description-length statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import description_length_summary

router = APIRouter(prefix="/api", tags=["mcp-registry"])


class DescriptionLengthBand(BaseModel):
    band: str
    count: int
    pct: float


class DescriptionLengthResponse(BaseModel):
    source: str | None
    total_servers: int
    bands: list[DescriptionLengthBand]
    mean_length: float
    missing_descriptions: int


@router.get(
    "/registry/description-length",
    response_model=DescriptionLengthResponse,
)
def get_description_length(
    source: str | None = None,
    limit: int = Query(default=20, ge=1),
    db: Session = Depends(get_session),
) -> DescriptionLengthResponse:
    summary = description_length_summary(db, source=source, limit=limit)
    return DescriptionLengthResponse(**summary)
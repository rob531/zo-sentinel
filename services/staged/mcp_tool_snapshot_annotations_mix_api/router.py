"""HTTP surface for the MCP tool snapshot annotations mix service."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import annotations_mix

router = APIRouter(prefix="/api", tags=["mcp-tool-snapshot"])


class AnnotationKey(BaseModel):
    key: str
    count: int
    pct: float


class AnnotationMixResponse(BaseModel):
    days: int
    source: Optional[str]
    total_snapshots: int
    keys: list[AnnotationKey]
    empty_annotations: int


@router.get(
    "/tool-snapshot/annotations-mix",
    response_model=AnnotationMixResponse,
)
def get_annotations_mix(
    days: int = Query(30),
    source: Optional[str] = Query(None),
    limit: int = Query(20),
    db: Session = Depends(get_session),
) -> AnnotationMixResponse:
    result = annotations_mix(
        db,
        days=days,
        source=source,
        limit=limit,
    )
    return AnnotationMixResponse(
        days=days,
        source=source,
        total_snapshots=result["total_snapshots"],
        keys=result["keys"],
        empty_annotations=result["empty_annotations"],
    )
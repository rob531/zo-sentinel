"""HTTP surface for MCP tool snapshot annotation flag statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import annotation_flag_summary

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["tool-snapshots"],
)


class AnnotationFlagCount(BaseModel):
    flag: str
    count: int
    pct: float


class AnnotationFlagSummaryResponse(BaseModel):
    total_rows: int
    servers: int
    flags: list[AnnotationFlagCount]
    no_annotation_rows: int


@router.get(
    "/annotation-flags",
    response_model=AnnotationFlagSummaryResponse,
)
def get_annotation_flag_summary(
    db: Session = Depends(get_session),
) -> AnnotationFlagSummaryResponse:
    return AnnotationFlagSummaryResponse(**annotation_flag_summary(db))
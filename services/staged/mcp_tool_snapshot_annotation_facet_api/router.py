"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import annotation_facets

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["mcp-tool-snapshots"],
)


class AnnotationKeyCount(BaseModel):
    key: str
    count: int


class AnnotatedToolCount(BaseModel):
    tool_name: str
    count: int


class AnnotationFacetsResponse(BaseModel):
    days: int
    total_snapshots: int
    annotated_snapshots: int
    annotation_coverage_pct: float
    by_annotation_key: list[AnnotationKeyCount]
    top_annotated_tools: list[AnnotatedToolCount]
    servers_annotated: int
    generated_at: str


@router.get("/annotation-facets", response_model=AnnotationFacetsResponse)
def get_annotation_facets(
    days: int = Query(default=30, description="Number of days of snapshots to inspect"),
    db: Session = Depends(get_session),
) -> AnnotationFacetsResponse:
    return AnnotationFacetsResponse(**annotation_facets(db, days))
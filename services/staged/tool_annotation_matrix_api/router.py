"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import annotation_matrix

router = APIRouter(prefix="/api", tags=["tool-annotation-matrix"])


class AnnotationMatrixItem(BaseModel):
    key: str
    tool_count: int
    server_count: int
    tool_pct: float


class AnnotationMatrixResponse(BaseModel):
    generated_at: str
    tool_count: int
    server_count: int
    annotations: list[AnnotationMatrixItem]


@router.get("/tools/annotation-matrix", response_model=AnnotationMatrixResponse)
def get_annotation_matrix(db: Session = Depends(get_session)) -> AnnotationMatrixResponse:
    result = annotation_matrix(db)
    return AnnotationMatrixResponse(
        generated_at=result["generated_at"],
        tool_count=result["tool_count"],
        server_count=result["server_count"],
        annotations=[AnnotationMatrixItem(**item) for item in result["annotations"]],
    )
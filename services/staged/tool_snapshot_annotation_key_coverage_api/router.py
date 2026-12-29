"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` and delegates annotation-key coverage aggregation to the
service logic layer using the application's SQLAlchemy session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import annotation_key_coverage

router = APIRouter(
    prefix="/api",
    tags=["tool-snapshot-annotation-key-coverage"],
)


class AnnotationKeyCoverage(BaseModel):
    key: str
    count: int
    pct: float


class AnnotationKeyCoverageResponse(BaseModel):
    annotation_keys: list[AnnotationKeyCoverage]
    total_snapshots: int
    snapshots_with_annotations: int
    distinct_keys: int


@router.get(
    "/tool-snapshots/annotation-key-coverage",
    response_model=AnnotationKeyCoverageResponse,
)
def get_annotation_key_coverage(
    db: Session = Depends(get_session),
) -> AnnotationKeyCoverageResponse:
    result = annotation_key_coverage(db)
    return AnnotationKeyCoverageResponse.model_validate(result)
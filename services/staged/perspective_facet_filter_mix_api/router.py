"""HTTP surface for the perspective facet-filter mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import facet_filter_mix

router = APIRouter(prefix="/api/perspectives", tags=["perspectives"])


class FacetFilterKeyMetrics(BaseModel):
    key: str
    perspectives: int
    distinct_values: int


class FacetFilterMixResponse(BaseModel):
    total_perspectives: int
    perspectives_with_filters: int
    perspectives_without_filters: int
    keys: list[FacetFilterKeyMetrics]


@router.get("/facet-filter-mix", response_model=FacetFilterMixResponse)
def get_facet_filter_mix(
    org_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=50),
    db: Session = Depends(get_session),
) -> FacetFilterMixResponse:
    return facet_filter_mix(db, org_id=org_id, limit=limit)
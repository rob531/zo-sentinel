"""HTTP surface for perspective facet-value coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, Perspective

from .logic import facet_value_coverage

router = APIRouter(
    prefix="/api/perspectives",
    tags=["perspectives"],
)


class FacetValueCoverageResponse(BaseModel):
    total_perspectives: int
    facets_seen: dict[str, int]
    uncovered_facets: list[str]
    perspectives_without_filters: list[int]


@router.get(
    "/facet-value-coverage",
    response_model=FacetValueCoverageResponse,
)
def get_facet_value_coverage(
    db: Session = Depends(get_session),
) -> FacetValueCoverageResponse:
    return FacetValueCoverageResponse(**facet_value_coverage(db))
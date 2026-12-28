"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting by the application. The route injects the real
application session and delegates persistence and aggregation to logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import facet_utilization

router = APIRouter(prefix="/api", tags=["perspective-facet-utilization"])


class FacetUtilization(BaseModel):
    facet: str
    value: str | None
    perspectives: int
    servers: int


class FacetUtilizationResponse(BaseModel):
    facets: list[FacetUtilization]
    total_perspectives: int


@router.get(
    "/perspectives/facet-utilization",
    response_model=FacetUtilizationResponse,
)
def get_facet_utilization(
    db: Session = Depends(get_session),
) -> FacetUtilizationResponse:
    return FacetUtilizationResponse.model_validate(facet_utilization(db))
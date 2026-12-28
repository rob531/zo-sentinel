"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting, injects the real database session, and
delegates facet-filter key aggregation to the service logic.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import facet_filter_key_counts

router = APIRouter(
    prefix="/api/perspective/facet-filter-keys",
    tags=["perspective"],
)


class FacetFilterKey(BaseModel):
    key: str
    perspectives: int


class FacetFilterKeyResponse(BaseModel):
    keys: list[FacetFilterKey]
    perspectives_scanned: int


@router.get("", response_model=FacetFilterKeyResponse)
def get_facet_filter_keys(
    db: Session = Depends(get_session),
) -> FacetFilterKeyResponse:
    result = facet_filter_key_counts(db)
    return FacetFilterKeyResponse(
        keys=[
            FacetFilterKey(key=key, perspectives=perspectives)
            for key, perspectives in result["keys"]
        ],
        perspectives_scanned=result["perspectives_scanned"],
    )
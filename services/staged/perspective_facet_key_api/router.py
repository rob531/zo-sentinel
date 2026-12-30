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

from .logic import get_facet_key_usage

router = APIRouter(prefix="/api", tags=["perspectives"])


class TopOrg(BaseModel):
    org_id: int
    count: int


class FacetKeyUsage(BaseModel):
    key: str
    perspective_count: int
    org_count: int
    top_orgs: list[TopOrg]


class FacetKeyUsageResponse(BaseModel):
    perspective_count: int
    distinct_key_count: int
    key_count: int
    keys: list[FacetKeyUsage]


@router.get(
    "/perspectives/facet-key-usage",
    response_model=FacetKeyUsageResponse,
)
def get_facet_key_usage_endpoint(
    db: Session = Depends(get_session),
) -> FacetKeyUsageResponse:
    return FacetKeyUsageResponse.model_validate(get_facet_key_usage(db))
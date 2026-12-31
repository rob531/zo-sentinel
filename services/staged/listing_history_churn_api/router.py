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

try:
    from .logic import compute_listing_churn as _compute_listing_churn
except ImportError:
    try:
        from .logic import get_listing_churn as _compute_listing_churn
    except ImportError:
        from .logic import listing_churn as _compute_listing_churn


router = APIRouter(prefix="/api/listing", tags=["listing-history-churn"])


class ListingChurnEntry(BaseModel):
    server_id: str
    distinct_listings: int
    change_events: int
    changed_fields: list[str]
    first_observed_at: str
    last_observed_at: str
    lane: str


class ListingChurnResponse(BaseModel):
    days: int
    server_count: int
    churn: list[ListingChurnEntry]
    top_churn_servers: list[str]


@router.get("/churn", response_model=ListingChurnResponse)
def get_listing_churn(
    days: int = Query(default=90, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> ListingChurnResponse:
    return _compute_listing_churn(db, days)
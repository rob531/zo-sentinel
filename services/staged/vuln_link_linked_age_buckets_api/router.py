"""router.py -- vulnerability link age-bucket API surface.

Exposes `router` and delegates data access to the service's logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_age_buckets

router = APIRouter(prefix="/api/vuln", tags=["vuln"])


class AgeBucket(BaseModel):
    bucket: str
    count: int
    servers: int


class AgeBucketsResponse(BaseModel):
    days: int
    total_links: int
    distinct_servers: int
    buckets: list[AgeBucket]
    null_linked_at_count: int


@router.get("/links/age-buckets", response_model=AgeBucketsResponse)
def get_link_age_buckets(
    days: int = Query(default=90, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> AgeBucketsResponse:
    return get_age_buckets(db, days)
"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import api_key_creation_age_buckets

router = APIRouter(
    prefix="/api/api-keys",
    tags=["api-key-creation-age-buckets"],
)


class AgeBucket(BaseModel):
    bucket: str
    count: int


class OrganizationAgeSummary(BaseModel):
    org_id: str
    total: int
    oldest_created_at: datetime | None


class AgeBucketResponse(BaseModel):
    total_keys: int
    buckets: list[AgeBucket]
    per_org: list[OrganizationAgeSummary]


@router.get("/age-buckets", response_model=AgeBucketResponse)
def get_age_buckets(
    org_id: str | None = None,
    db: Session = Depends(get_session),
) -> AgeBucketResponse:
    result = api_key_creation_age_buckets(db, org_id=org_id)
    return AgeBucketResponse(**result)
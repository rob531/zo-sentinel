"""HTTP router for canonical merge-depth reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import canonical_merge_depth

router = APIRouter(
    prefix="/api/identity",
    tags=["identity"],
)


class CanonicalMergeGroup(BaseModel):
    canonical_server_id: str
    identity_class: str
    member_count: int
    members: list[str]
    rules: list[str]


class CanonicalMergeDepthResponse(BaseModel):
    total_identities: int
    canonical_groups: int
    multi_member_groups: int
    max_group_size: int
    groups: list[CanonicalMergeGroup]


@router.get(
    "/canonical-merge-depth",
    response_model=CanonicalMergeDepthResponse,
)
def get_canonical_merge_depth(
    db: Session = Depends(get_session),
    limit: int = Query(50),
) -> CanonicalMergeDepthResponse:
    clamped_limit = max(1, min(200, limit))
    result = canonical_merge_depth(db, clamped_limit)
    return CanonicalMergeDepthResponse(**result)
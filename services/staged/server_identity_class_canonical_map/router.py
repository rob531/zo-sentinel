"""HTTP surface for the server identity canonical map service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import canonical_map

router = APIRouter(
    prefix="/api/server-identity",
    tags=["server-identity"],
)


class IdentityClassSummary(BaseModel):
    identity_class: str
    member_count: int
    distinct_canonical: int


class CanonicalCluster(BaseModel):
    canonical_server_id: str
    member_count: int


class CanonicalMapResponse(BaseModel):
    total: int
    classes: list[IdentityClassSummary]
    canonical_clusters: list[CanonicalCluster]


@router.get("/canonical-map", response_model=CanonicalMapResponse)
def get_canonical_map(db: Session = Depends(get_session)) -> CanonicalMapResponse:
    return CanonicalMapResponse(**canonical_map(db))
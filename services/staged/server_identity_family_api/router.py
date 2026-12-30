"""HTTP surface for canonical MCP server identity families."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import list_identity_families

router = APIRouter(prefix="/api", tags=["identity"])


class IdentityClassCounts(BaseModel):
    servers: int
    families: int


class IdentityFamily(BaseModel):
    canonical_server_id: str
    member_count: int
    identity_classes: list[str]
    rule: str | None
    members: list[str]


class IdentityFamiliesResponse(BaseModel):
    total_servers: int
    class_counts: dict[str, IdentityClassCounts]
    families: list[IdentityFamily]
    truncated: bool


@router.get("/identity/families", response_model=IdentityFamiliesResponse)
def get_identity_families(
    limit: int = Query(default=50, ge=1, le=500),
    class_: str | None = Query(default=None, alias="class"),
    db: Session = Depends(get_session),
) -> IdentityFamiliesResponse:
    result = list_identity_families(db, limit=limit, class_filter=class_)
    return IdentityFamiliesResponse(
        total_servers=result["total_servers"],
        class_counts=result["class_counts"],
        families=result["families"],
        truncated=result["truncated"],
    )
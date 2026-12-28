"""HTTP surface for duplicate MCP tool-description hash reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_sha_duplicates

router = APIRouter(prefix="/api", tags=["mcp-tool-snapshots"])


class ShaDuplicateGroup(BaseModel):
    tool_sha256: str
    occurrences: int
    servers: int
    tool_names: list[str]


class ShaDuplicatesResponse(BaseModel):
    total: int
    distinct_sha: int
    duplicate_groups: int
    duplicate_rows: int
    groups: list[ShaDuplicateGroup]


@router.get(
    "/tool-snapshots/sha-duplicates",
    response_model=ShaDuplicatesResponse,
)
def get_sha_duplicates(
    limit: int = Query(default=25, ge=1),
    db: Session = Depends(get_session),
) -> ShaDuplicatesResponse:
    result = compute_sha_duplicates(db)
    groups = list(result.get("groups", []))[:limit]
    return ShaDuplicatesResponse(
        total=result["total"],
        distinct_sha=result["distinct_sha"],
        duplicate_groups=result["duplicate_groups"],
        duplicate_rows=result["duplicate_rows"],
        groups=groups,
    )
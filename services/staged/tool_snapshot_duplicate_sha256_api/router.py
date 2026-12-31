"""HTTP surface for duplicate tool SHA-256 analysis across MCP servers."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import duplicate_sha256_report

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["tool-snapshots"],
)


class DuplicateGroupResponse(BaseModel):
    tool_sha256: str
    servers: int
    server_ids: list[str]
    occurrences: int


class DuplicateSha256Response(BaseModel):
    total_snapshots: int
    distinct_sha256: int
    duplicated_sha256_count: int
    duplicate_groups: list[DuplicateGroupResponse]
    top_duplicated_server_count: int


@router.get(
    "/duplicate-sha256",
    response_model=DuplicateSha256Response,
)
def get_duplicate_sha256(
    db: Session = Depends(get_session),
) -> DuplicateSha256Response:
    return DuplicateSha256Response(**duplicate_sha256_report(db))
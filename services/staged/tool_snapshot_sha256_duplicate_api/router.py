"""HTTP surface for tool snapshot SHA-256 duplicate detection."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import get_sha256_duplicates

router = APIRouter(prefix="/api", tags=["tool-snapshot-sha256-duplicates"])


class DuplicateGroup(BaseModel):
    server_id: str
    tool_name: str
    hash_count: int
    hashes: list[str]
    first_seen: str
    last_seen: str


class DuplicateResponse(BaseModel):
    days: int
    duplicates: list[DuplicateGroup]
    server_count: int
    tool_count: int
    generated_at: str


def _isoformat(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


@router.get(
    "/tools/sha256/duplicates",
    response_model=DuplicateResponse,
)
def read_sha256_duplicates(
    days: int = Query(default=90, ge=1),
    db: Session = Depends(get_session),
) -> DuplicateResponse:
    result = get_sha256_duplicates(db, days)

    if isinstance(result, dict):
        raw_groups = result.get("duplicates", [])
        server_count = int(result.get("server_count", 0))
        tool_count = int(result.get("tool_count", 0))
        generated_at = result.get("generated_at")
    else:
        raw_groups = result
        server_count = 0
        tool_count = 0
        generated_at = None

    groups = [
        DuplicateGroup(
            server_id=str(group["server_id"]),
            tool_name=str(group["tool_name"]),
            hash_count=int(group["hash_count"]),
            hashes=[str(value) for value in group["hashes"]],
            first_seen=_isoformat(group["first_seen"]),
            last_seen=_isoformat(group["last_seen"]),
        )
        for group in raw_groups
    ]

    if not server_count:
        server_count = len({group.server_id for group in groups})
    if not tool_count:
        tool_count = len({group.tool_name for group in groups})
    if not generated_at:
        generated_at = datetime.now(timezone.utc).isoformat()

    return DuplicateResponse(
        days=days,
        duplicates=groups,
        server_count=server_count,
        tool_count=tool_count,
        generated_at=_isoformat(generated_at),
    )
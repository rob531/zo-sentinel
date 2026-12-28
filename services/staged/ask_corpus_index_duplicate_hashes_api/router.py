"""HTTP surface for duplicate answer-corpus hash detection."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import find_duplicates

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class DuplicateHashesResponse(BaseModel):
    duplicate_hashes: int
    duplicate_rows: int
    excess_rows: int
    missing_hash: int
    top: list[dict]
    total_hashes: int


def _as_iso(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _is_recent(value: object, cutoff: datetime) -> bool:
    if not isinstance(value, str):
        return True
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed >= cutoff


@router.get("/duplicate-hashes", response_model=DuplicateHashesResponse)
def get_duplicate_hashes(
    limit: int = 20,
    days: int = 0,
    db: Session = Depends(get_session),
) -> DuplicateHashesResponse:
    statement = select(
        AskCorpusDoc.server_id,
        AskCorpusDoc.content_hash,
        AskCorpusDoc.indexed_at,
        AskCorpusDoc.snippet,
    )
    rows = []
    for row in db.execute(statement):
        rows.append(
            {
                "server_id": str(row.server_id),
                "content_hash": row.content_hash,
                "indexed_at": _as_iso(row.indexed_at),
                "snippet": row.snippet,
            }
        )

    if days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        rows = [row for row in rows if _is_recent(row["indexed_at"], cutoff)]

    result = dict(find_duplicates(rows))
    result.setdefault(
        "missing_hash",
        sum(1 for row in rows if not row["content_hash"]),
    )
    result["top"] = list(result.get("top", []))[: max(0, limit)]
    return DuplicateHashesResponse(**result)
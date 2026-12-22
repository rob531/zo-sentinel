"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import corpus_index_age

router = APIRouter(prefix="/api/ask/corpus", tags=["ask_corpus_index_age"])


class Bucket(BaseModel):
    label: str = Field(..., description="Bucket label: lt_7d, 7_30d, gt_30d, or never")
    server_count: int = Field(..., description="Number of servers in this bucket")


class IndexAgeResponse(BaseModel):
    registry_servers: int = Field(..., description="Total servers in the registry")
    indexed_servers: int = Field(..., description="Servers with an index entry")
    coverage_ratio: float = Field(..., description="indexed_servers / registry_servers rounded to 4 dp")
    stale_days: int = Field(..., description="Stale threshold in days")
    stale_servers: int = Field(..., description="Servers whose index is older than stale_days")
    buckets: list[Bucket] = Field(..., description="Distribution of servers across age buckets")


@router.get("/index-age", response_model=IndexAgeResponse)
def get_index_age(
    stale_days: int = Query(30, ge=0, description="Stale threshold in days"),
    db: Session = Depends(get_session),
) -> IndexAgeResponse:
    """Return freshness statistics for the ask_corpus_index."""
    rows = db.execute(select(AskCorpusDoc)).scalars().all()
    rows_dict = [
        {
            "server_id": r.server_id,
            "indexed_at": r.indexed_at.isoformat() if r.indexed_at else None,
            "snippet": r.snippet,
            "terms": r.terms,
            "content_hash": r.content_hash,
        }
        for r in rows
    ]
    now_iso = datetime.now(timezone.utc).isoformat()
    result = corpus_index_age(rows_dict, now_iso, stale_days)
    return IndexAgeResponse(**result)
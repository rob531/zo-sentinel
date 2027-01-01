from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import ask_corpus_freshness_gap

router = APIRouter(prefix="/api/ask/corpus", tags=["ask-corpus"])


class ServerFreshness(BaseModel):
    server_id: str
    docs: int
    indexed_latest: str | None
    age_days: float | None
    bucket: str
    dup_hash_groups: int
    thin: bool


class CorpusTotals(BaseModel):
    servers: int
    docs: int
    duplicate_groups: int
    thin_servers: int


class FreshnessGapResponse(BaseModel):
    days: int
    servers: list[ServerFreshness]
    totals: CorpusTotals


@router.get("/freshness", response_model=FreshnessGapResponse)
def get_freshness(
    days: int = 30,
    db: Session = Depends(get_session),
) -> FreshnessGapResponse:
    result = ask_corpus_freshness_gap(db, days)
    return FreshnessGapResponse(
        days=days,
        servers=result["servers"],
        totals=result["totals"],
    )
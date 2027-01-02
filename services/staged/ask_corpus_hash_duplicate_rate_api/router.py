"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the ask-corpus hash-duplication endpoint. Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import ask_corpus_hash_duplicate_rate

router = APIRouter(prefix="/api", tags=["ask-corpus"])


class TopDuplicateResponse(BaseModel):
    content_hash: str
    rows: int
    servers: int
    sample_server_id: str | None


class ServerDuplicateResponse(BaseModel):
    server_id: str | None
    rows: int
    distinct_hashes: int


class HashDuplicateRateResponse(BaseModel):
    total_rows: int
    hashed_rows: int
    unhashed_rows: int
    distinct_hashes: int
    duplicate_rows: int
    duplicate_pct: float
    top_duplicates: list[TopDuplicateResponse]
    servers_with_most_duplicates: list[ServerDuplicateResponse]
    generated_at: str


@router.get(
    "/ask-corpus/hash-duplication",
    response_model=HashDuplicateRateResponse,
)
def get_hash_duplicate_rate(
    limit: int = 20,
    db: Session = Depends(get_session),
) -> HashDuplicateRateResponse:
    result = ask_corpus_hash_duplicate_rate(db, limit=limit)
    return HashDuplicateRateResponse(**result)
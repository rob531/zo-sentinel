"""router.py -- the ask-corpus term statistics API surface."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_corpus_term_stats

router = APIRouter(prefix="/api/ask/corpus-term-stats", tags=["ask"])


class TermCount(BaseModel):
    term: str
    doc_count: int


class ServerDocCount(BaseModel):
    server_id: str
    doc_count: int
    last_indexed_at: datetime | None


class CorpusTermStatsResponse(BaseModel):
    total_docs: int
    total_servers: int
    top_terms: list[TermCount]
    servers_by_doc_count: list[ServerDocCount]
    empty_term_docs: int
    generated_at: datetime


@router.get("", response_model=CorpusTermStatsResponse)
def corpus_term_stats(
    limit: int = 20,
    db: Session = Depends(get_session),
) -> CorpusTermStatsResponse:
    return CorpusTermStatsResponse.model_validate(get_corpus_term_stats(db, limit))
"""HTTP surface for the ask corpus vocabulary profile."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_corpus_terms

router = APIRouter(prefix="/api", tags=["ask"])


class CorpusTerm(BaseModel):
    term: str
    doc_count: int


class CorpusTermsResponse(BaseModel):
    total_servers: int
    total_documents: int
    terms: list[CorpusTerm]
    generated_at: datetime


@router.get("/ask/corpus-terms", response_model=CorpusTermsResponse)
def get_ask_corpus_terms(
    db: Session = Depends(get_session),
    limit: int = Query(default=100, ge=1),
) -> CorpusTermsResponse:
    return CorpusTermsResponse(**get_corpus_terms(db, limit))
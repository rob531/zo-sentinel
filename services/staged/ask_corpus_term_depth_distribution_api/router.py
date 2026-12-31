"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates all work to the logic layer.
"""
from __future__ import annotations

from datetime import datetime
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# logic layer provides the heavy lifting; it returns a dict compatible with
# the response model defined below.
from .logic import term_depth_distribution

router = APIRouter(prefix="/api", tags=["ask_corpus_term_depth_distribution"])


class TermBuckets(BaseModel):
    zero: int = Field(..., description="Docs with 0 terms")
    one_to_three: int = Field(..., description="Docs with 1‑3 terms")
    four_to_eight: int = Field(..., description="Docs with 4‑8 terms")
    nine_to_sixteen: int = Field(..., description="Docs with 9‑16 terms")
    seventeen_plus: int = Field(..., description="Docs with ≥17 terms")


class ServerStats(BaseModel):
    doc_count: int = Field(..., description="Number of docs indexed on this server")
    term_buckets: TermBuckets
    avg_terms_per_doc: float = Field(..., description="Average number of terms per doc on this server")


class Totals(BaseModel):
    docs: int = Field(..., description="Total number of indexed docs")
    distinct_terms: int = Field(..., description="Count of distinct terms across all docs")
    duplicate_docs: int = Field(..., description="Number of docs sharing a content_hash")


class TopTerm(BaseModel):
    term: str
    count: int


class CorpusTermDepthResponse(BaseModel):
    servers: dict[str, ServerStats] = Field(..., description="Per‑server statistics")
    totals: Totals
    top_terms: list[TopTerm] = Field(..., description="25 most frequent terms")
    generated_at: datetime = Field(..., description="Timestamp of response generation")


@router.get(
    "/ask/corpus-term-depth",
    response_model=CorpusTermDepthResponse,
    summary="Distribution of term depths across the ask corpus",
)
def get_corpus_term_depth_distribution(
    db: Session = Depends(get_session),
) -> CorpusTermDepthResponse:
    """Delegate to the logic layer and return a typed response."""
    raw = term_depth_distribution(db)
    # The logic layer already returns a dict matching the response model,
    # but we coerce it through the Pydantic model to guarantee validation.
    return CorpusTermDepthResponse(**raw)
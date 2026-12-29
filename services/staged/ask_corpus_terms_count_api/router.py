"""HTTP surface for corpus term-count statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import terms_count_distribution

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class TermsCountBucket(BaseModel):
    label: str
    count: int


class TermsCountResponse(BaseModel):
    total_docs: int
    distinct_servers: int
    buckets: list[TermsCountBucket]
    max_terms: int
    median_terms: float


@router.get("/terms-count", response_model=TermsCountResponse)
def get_terms_count(db: Session = Depends(get_session)) -> TermsCountResponse:
    stats = terms_count_distribution(db)
    raw_buckets = stats["buckets"]
    if isinstance(raw_buckets, dict):
        buckets = [
            {"label": label, "count": count}
            for label, count in raw_buckets.items()
        ]
    else:
        buckets = raw_buckets

    return TermsCountResponse(
        total_docs=stats["total_docs"],
        distinct_servers=stats["distinct_servers"],
        buckets=buckets,
        max_terms=stats["max_terms"],
        median_terms=stats["median_terms"],
    )
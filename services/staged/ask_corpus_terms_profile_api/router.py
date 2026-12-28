"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_terms_profile

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class TermCount(BaseModel):
    term: str
    doc_count: int


class TermsProfileResponse(BaseModel):
    terms: list[TermCount]
    total_terms: int


@router.get("/terms", response_model=TermsProfileResponse)
def get_terms(
    db: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1, le=1000),
) -> TermsProfileResponse:
    result = get_terms_profile(db, limit)

    if isinstance(result, dict):
        raw_terms = result.get("terms", [])
        total_terms = int(result.get("total_terms", len(raw_terms)))
    elif isinstance(result, tuple) and len(result) == 2:
        raw_terms, total_terms = result
        total_terms = int(total_terms)
    else:
        raw_terms = result
        total_terms = len(raw_terms)

    terms = [
        TermCount(
            term=str(item["term"]),
            doc_count=int(item["doc_count"]),
        )
        for item in raw_terms
    ]
    return TermsProfileResponse(terms=terms, total_terms=total_terms)
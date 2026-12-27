"""HTTP surface for the ask corpus top-terms API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_top_terms

router = APIRouter(prefix="/api/ask", tags=["ask"])


class TermCount(BaseModel):
    term: str
    doc_count: int


class TopTermsResponse(BaseModel):
    documents: int
    distinct_terms: int
    terms: list[TermCount]


@router.get("/top-terms", response_model=TopTermsResponse, status_code=200)
def read_top_terms(limit: int = 25, db: Session = Depends(get_session)) -> TopTermsResponse:
    limit = max(1, min(200, limit))
    payload = get_top_terms(db, limit)
    return TopTermsResponse(**payload)
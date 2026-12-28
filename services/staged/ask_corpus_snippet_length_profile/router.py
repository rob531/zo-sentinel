"""HTTP surface for the ask-corpus snippet length profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import snippet_length_profile

router = APIRouter(
    prefix="/api/ask-corpus",
    tags=["ask-corpus"],
)


class SnippetLengthProfileSource(BaseModel):
    registry_source: str
    docs: int
    snippet_len_min: int
    snippet_len_median: float
    snippet_len_max: int
    avg_terms: float
    distinct_hashes: int
    duplicate_hashes: int


class SnippetLengthProfileResponse(BaseModel):
    sources: list[SnippetLengthProfileSource]


@router.get(
    "/snippet-length-profile",
    response_model=SnippetLengthProfileResponse,
)
def get_snippet_length_profile(
    db: Session = Depends(get_session),
) -> SnippetLengthProfileResponse:
    return SnippetLengthProfileResponse(
        sources=snippet_length_profile(db),
    )
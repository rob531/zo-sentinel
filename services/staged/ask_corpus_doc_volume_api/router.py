"""HTTP surface for the ask corpus document-volume API."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import get_document_volume_profiles

router = APIRouter(
    prefix="/api/ask/corpus/docs",
    tags=["ask-corpus"],
)


class DocumentVolumeProfile(BaseModel):
    server_id: str
    doc_count: int
    distinct_term_count: int
    avg_snippet_chars: float
    first_indexed_at: datetime | None
    last_indexed_at: datetime | None
    stale_doc_count: int


class DocumentVolumeResponse(BaseModel):
    count: int
    generated_at: datetime
    docs: list[DocumentVolumeProfile]


@router.get("", response_model=DocumentVolumeResponse)
def get_document_volume(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_session),
) -> DocumentVolumeResponse:
    profiles = get_document_volume_profiles(db, limit=limit)
    return DocumentVolumeResponse(
        count=len(profiles),
        generated_at=datetime.now(timezone.utc),
        docs=profiles,
    )
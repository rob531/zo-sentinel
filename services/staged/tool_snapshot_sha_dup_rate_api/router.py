"""HTTP surface for tool snapshot SHA-256 duplication metrics."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import get_sha_dup_rate

router = APIRouter(prefix="/api/tool-snapshots", tags=["tool-snapshots"])


class DuplicateShaEntry(BaseModel):
    tool_sha256: str
    count: int
    server_ids: list[str]
    tool_names: list[str]


class ShaDupRateResponse(BaseModel):
    read_date: date | None
    total_tools: int
    distinct_sha256: int
    dup_sha256_count: int
    duplicate_ratio: float
    top_duplicates: list[DuplicateShaEntry]


@router.get("/sha-dup-rate", response_model=ShaDupRateResponse)
def sha_dup_rate(
    db: Session = Depends(get_session),
    read_date: date | None = None,
) -> ShaDupRateResponse:
    result = get_sha_dup_rate(db, read_date=read_date)
    return ShaDupRateResponse(**result)
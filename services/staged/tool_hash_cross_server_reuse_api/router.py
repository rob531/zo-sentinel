"""HTTP surface for cross-server tool hash reuse analysis."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import cross_server_hash_reuse

router = APIRouter(prefix="/api", tags=["tools"])


class ReusedToolHashResponse(BaseModel):
    tool_sha256: str
    server_count: int
    tool_names: list[str]
    occurrences: int


class CrossServerHashReuseResponse(BaseModel):
    reused: list[ReusedToolHashResponse]
    total_reused: int


@router.get(
    "/tools/cross-server-hash-reuse",
    response_model=CrossServerHashReuseResponse,
)
def get_cross_server_hash_reuse(
    db: Session = Depends(get_session),
) -> CrossServerHashReuseResponse:
    return CrossServerHashReuseResponse(
        **cross_server_hash_reuse(db),
    )
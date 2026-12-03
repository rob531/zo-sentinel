"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

# The logic module provides the core computation.
# It returns a dict compatible with the response model defined below.
from .logic import verdict_age_distribution

router = APIRouter(prefix="/api", tags=["verdict_age_distribution"])


class Bucket(BaseModel):
    bucket: str
    total: int
    by_tier: Dict[str, int]


class AgeDistributionResponse(BaseModel):
    buckets: List[Bucket]
    never_assessed: int
    source: Optional[str] = None
    generated_at: datetime


@router.get(
    "/verdict/age-buckets",
    response_model=AgeDistributionResponse,
    summary="Distribution of verdict ages by bucket and risk tier",
)
def get_age_buckets(
    *,
    db: Session = Depends(get_session),
    source: Optional[str] = None,
    bucket_days: int = 7,
) -> AgeDistributionResponse:
    """
    Return the age‑bucket histogram for server verdicts.

    Parameters
    ----------
    db: Session
        The SQLAlchemy session injected by FastAPI.
    source: Optional[str]
        If provided, filters `McpServerRegistry.registry_source` to this value.
    bucket_days: int
        Size of the bucket window in days (default 7). Currently unused by the
        underlying logic but kept for API compatibility.

    Returns
    -------
    AgeDistributionResponse
        Structured response containing bucket counts, per‑tier breakdowns,
        never‑assessed count, the source filter (if any), and generation timestamp.
    """
    result = verdict_age_distribution(db, source=source, bucket_days=bucket_days)
    # `result` is expected to be a dict matching the fields of AgeDistributionResponse.
    return AgeDistributionResponse(**result)
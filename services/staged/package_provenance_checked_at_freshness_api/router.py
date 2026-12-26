"""HTTP surface for package provenance checked-at freshness."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import provenance_checked_at_freshness

router = APIRouter(prefix="/api/provenance", tags=["package-provenance"])


class FreshnessBand(BaseModel):
    band: str
    count: int


class EcosystemCount(BaseModel):
    ecosystem: str
    count: int


class CheckedAtFreshnessResponse(BaseModel):
    source: Literal["mcp_package_provenance"]
    bands: list[FreshnessBand]
    newest_checked_at: datetime | None
    total: int
    by_ecosystem: list[EcosystemCount]


@router.get(
    "/checked-at-freshness",
    response_model=CheckedAtFreshnessResponse,
)
def get_checked_at_freshness(
    db: Session = Depends(get_session),
) -> CheckedAtFreshnessResponse:
    return provenance_checked_at_freshness(db)
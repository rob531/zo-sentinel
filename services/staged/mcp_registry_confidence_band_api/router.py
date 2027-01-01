"""HTTP surface for the MCP registry confidence-band service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import confidence_band_histogram

router = APIRouter(
    prefix="/api/registry/confidence-bands",
    tags=["mcp-registry-confidence-bands"],
)


class ConfidenceBand(BaseModel):
    band: str
    count: int
    share: float
    verdicts: dict[str, int]


class UnknownConfidence(BaseModel):
    count: int


class ConfidenceBandResponse(BaseModel):
    total: int
    bands: list[ConfidenceBand]
    unknown: UnknownConfidence


@router.get("", response_model=ConfidenceBandResponse)
def get_confidence_bands(
    db: Session = Depends(get_session),
) -> ConfidenceBandResponse:
    result = confidence_band_histogram(db)
    return ConfidenceBandResponse(
        total=result["total"],
        bands=[ConfidenceBand(**band) for band in result["bands"]],
        unknown=UnknownConfidence(**result["unknown"]),
    )
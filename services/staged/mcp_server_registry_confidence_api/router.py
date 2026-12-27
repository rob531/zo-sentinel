"""HTTP surface for the MCP server registry confidence-band API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import confidence_bands

router = APIRouter(prefix="/api/registry", tags=["mcp-server-registry-confidence"])


class ConfidenceBand(BaseModel):
    band: str
    count: int


class ConfidenceBandsResponse(BaseModel):
    total: int
    scored: int
    null_count: int
    bands: list[ConfidenceBand]


@router.get("/confidence-bands", response_model=ConfidenceBandsResponse)
def get_confidence_bands(db: Session = Depends(get_session)) -> ConfidenceBandsResponse:
    result = confidence_bands(db)
    return ConfidenceBandsResponse(**result)
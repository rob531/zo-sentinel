"""HTTP surface for the registry trust-score band profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import trust_score_band_profile

router = APIRouter(
    prefix="/api/profile/registry/trust-score-band",
    tags=["registry"],
)


class TrustScoreBandCount(BaseModel):
    band: int | str
    count: int


class TrustScoreBandProfileResponse(BaseModel):
    total: int
    bands: list[TrustScoreBandCount]
    null_count: int
    scored_count: int


@router.get("", response_model=TrustScoreBandProfileResponse)
def get_trust_score_band_profile(
    db: Session = Depends(get_session),
) -> TrustScoreBandProfileResponse:
    profile = trust_score_band_profile(db)
    return TrustScoreBandProfileResponse(**profile)
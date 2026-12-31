"""HTTP surface for first-seen-to-assessment reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import first_seen_to_assessment

router = APIRouter(prefix="/api/registry", tags=["first-seen-to-assessment"])


class BandCount(BaseModel):
    band: str
    count: int


class FirstSeenToAssessmentResponse(BaseModel):
    bands: list[BandCount]
    total: int
    never_assessed: int


@router.get(
    "/first-seen-to-assessment",
    response_model=FirstSeenToAssessmentResponse,
)
def get_first_seen_to_assessment(
    db: Session = Depends(get_session),
) -> FirstSeenToAssessmentResponse:
    return FirstSeenToAssessmentResponse(**first_seen_to_assessment(db))
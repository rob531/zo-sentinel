"""HTTP surface for threat-intel indicator type profiles."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import indicator_type_profiles

router = APIRouter(prefix="/api", tags=["threat-intel"])


class IndicatorTypeProfile(BaseModel):
    indicator_type: str
    count: int
    aggregator_count: int
    sources: int
    latest_fetched_at: str | None


class IndicatorTypeProfileResponse(BaseModel):
    indicator_types: list[IndicatorTypeProfile]


@router.get(
    "/threat-intel/indicator-types",
    response_model=IndicatorTypeProfileResponse,
)
def get_indicator_type_profiles(
    db: Session = Depends(get_session),
) -> IndicatorTypeProfileResponse:
    return IndicatorTypeProfileResponse(
        indicator_types=indicator_type_profiles(db)
    )
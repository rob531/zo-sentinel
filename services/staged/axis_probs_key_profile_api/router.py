"""HTTP surface for profiling probability keys emitted by axis scores."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_probs_key_profile

router = APIRouter(prefix="/api/axis", tags=["axis"])


class ProbabilityKeyProfile(BaseModel):
    key: str
    count: int
    axes: list[str]


class ProbsKeyProfileResponse(BaseModel):
    total_rows: int
    parsed_rows: int
    distinct_keys: int
    keys: list[ProbabilityKeyProfile]


@router.get("/probs-key-profile", response_model=ProbsKeyProfileResponse)
def get_probs_key_profile_endpoint(
    db: Session = Depends(get_session),
    since: datetime | None = None,
) -> ProbsKeyProfileResponse:
    profile = get_probs_key_profile(db, since=since)
    return ProbsKeyProfileResponse(
        total_rows=profile["total_rows"],
        parsed_rows=profile["parsed_rows"],
        distinct_keys=profile["distinct_keys"],
        keys=[
            ProbabilityKeyProfile(
                key=item["key"],
                count=item["count"],
                axes=item["axes"],
            )
            for item in profile["keys"]
        ],
    )
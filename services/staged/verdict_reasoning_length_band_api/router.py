"""HTTP surface for verdict reasoning length-band reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import verdict_reasoning_length_band

router = APIRouter(prefix="/api", tags=["verdict-reasoning-length-band"])


class VerdictBandResponse(BaseModel):
    verdict: str
    total: int
    bands: dict[str, int]
    avg_length: float


class VerdictReasoningLengthBandResponse(BaseModel):
    total_rows: int
    by_band: dict[str, int]
    by_verdict: list[VerdictBandResponse]


@router.get(
    "/registry/verdict-reasoning-length-band",
    response_model=VerdictReasoningLengthBandResponse,
)
def get_verdict_reasoning_length_band(
    db: Session = Depends(get_session),
) -> VerdictReasoningLengthBandResponse:
    result = verdict_reasoning_length_band(db)
    return VerdictReasoningLengthBandResponse(
        total_rows=result["total_rows"],
        by_band=result["by_band"],
        by_verdict=[
            VerdictBandResponse(
                verdict=row["verdict"],
                total=row["total"],
                bands=row["bands"],
                avg_length=row["avg_length"],
            )
            for row in result["by_verdict"]
        ],
    )
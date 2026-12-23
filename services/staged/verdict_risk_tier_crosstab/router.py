"""HTTP surface for the verdict/risk-tier crosstab service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import verdict_risk_tier_crosstab

router = APIRouter(prefix="/api/registry", tags=["verdict-risk-tier-crosstab"])


class CrosstabCell(BaseModel):
    verdict: str | None
    risk_tier: str | None
    count: int


class CrosstabResponse(BaseModel):
    total: int
    agreements: int
    disagreements: int
    cells: list[CrosstabCell]


@router.get("/verdict-tier-crosstab", response_model=CrosstabResponse)
def get_verdict_tier_crosstab(
    db: Session = Depends(get_session),
) -> CrosstabResponse:
    result = verdict_risk_tier_crosstab(db)
    return CrosstabResponse(
        total=result["total"],
        agreements=result["agreements"],
        disagreements=result["disagreements"],
        cells=[
            CrosstabCell(
                verdict=cell["verdict"],
                risk_tier=cell["risk_tier"],
                count=cell["count"],
            )
            for cell in result["cells"]
        ],
    )
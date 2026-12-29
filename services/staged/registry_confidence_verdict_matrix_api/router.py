"""router.py -- the service's HTTP surface for confidence/verdict analysis.

Exposes `router` for the service spine. The endpoint injects the real
application session and delegates all data access to the service logic.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import confidence_verdict_matrix

router = APIRouter(prefix="/api", tags=["registry-confidence-verdict-matrix"])

_BAND_ORDER = {"none": 0, "low": 1, "mid": 2, "high": 3}


class MatrixCell(BaseModel):
    verdict: str
    band: str
    count: int


class VerdictCount(BaseModel):
    verdict: str
    count: int


class MatrixSummary(BaseModel):
    total_servers: int
    verdicts_missing_confidence: int
    mean_confidence: float | None
    verdict_counts: dict[str, int]


class ConfidenceVerdictMatrixResponse(BaseModel):
    matrix: list[MatrixCell]
    verdict_counts: list[VerdictCount]
    summary: MatrixSummary


@router.get(
    "/registry/confidence-verdict-matrix",
    response_model=ConfidenceVerdictMatrixResponse,
)
def get_confidence_verdict_matrix(
    db: Session = Depends(get_session),
) -> ConfidenceVerdictMatrixResponse:
    result = confidence_verdict_matrix(db)

    matrix = sorted(
        result["matrix"],
        key=lambda cell: (
            cell["verdict"],
            _BAND_ORDER.get(cell["band"], len(_BAND_ORDER)),
        ),
    )
    verdict_counts = sorted(
        result["verdict_counts"],
        key=lambda item: item["verdict"],
    )

    return ConfidenceVerdictMatrixResponse(
        matrix=matrix,
        verdict_counts=verdict_counts,
        summary=result["summary"],
    )
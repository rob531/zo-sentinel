"""HTTP surface for verdict reasoning coverage auditing."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import verdict_reasoning_coverage

router = APIRouter(
    prefix="/api",
    tags=["mcp-server-registry-verdict-reasoning"],
)


class VerdictCoverage(BaseModel):
    verdict: str | None
    count: int
    with_reasoning: int


class VerdictReasoningCoverageResponse(BaseModel):
    total: int
    with_reasoning: int
    without_reasoning: int
    missing_confidence: int
    coverage_ratio: float
    by_verdict: list[VerdictCoverage]


@router.get(
    "/registry/verdict-reasoning-coverage",
    response_model=VerdictReasoningCoverageResponse,
)
def get_verdict_reasoning_coverage(
    db: Session = Depends(get_session),
) -> VerdictReasoningCoverageResponse:
    return VerdictReasoningCoverageResponse(**verdict_reasoning_coverage(db))
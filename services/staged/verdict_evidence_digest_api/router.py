"""HTTP surface for the verdict evidence digest service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_evidence_digest

router = APIRouter(prefix="/api", tags=["verdict-evidence-digest"])


class EvidenceDigestAxis(BaseModel):
    axis_name: str
    label: str | None = None
    p_top: float | None = None
    p_critical: float | None = None
    p_danger: float | None = None
    escalated: bool = False
    escalated_to: str | None = None


class EvidenceDigestSummary(BaseModel):
    axis_count: int
    mean_p_top: float | None = None
    top_axis: str | None = None
    top_axis_p_top: float | None = None
    low_confidence_axes: list[str] = []


class EvidenceDigestResponse(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None
    verdict: str | None = None
    confidence: float | None = None
    decision_rule_version: str | None = None
    model_version: str | None = None
    scored_at: str | None = None
    axes: list[EvidenceDigestAxis]
    summary: EvidenceDigestSummary


@router.get(
    "/servers/{server_id}/evidence-digest",
    response_model=EvidenceDigestResponse,
)
def get_server_evidence_digest(
    server_id: str,
    db: Session = Depends(get_session),
) -> EvidenceDigestResponse:
    digest = get_evidence_digest(db, server_id)
    if digest is None:
        raise HTTPException(status_code=404, detail="Server not found")
    return EvidenceDigestResponse.model_validate(digest)
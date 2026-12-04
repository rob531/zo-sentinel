"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# The logic function that performs the aggregation.
# It must return an iterable of mappings with the keys used below.
from .logic import axis_model_version_cohort

router = APIRouter(prefix="/api", tags=["axis_model_version_cohort"])


class Cohort(BaseModel):
    decision_rule_version: str | None = Field(..., description="Decision rule version")
    model_version: str | None = Field(..., description="Model version")
    rows: int = Field(..., description="Number of rows in the cohort")
    servers: int = Field(..., description="Distinct server_id count")
    mean_p_top: float = Field(..., description="Mean of p_top")
    mean_p_critical: float = Field(..., description="Mean of p_critical")
    escalated: int = Field(..., description="Number of escalated rows")
    first_scored_at: datetime = Field(..., description="Earliest scored_at timestamp")
    last_scored_at: datetime = Field(..., description="Latest scored_at timestamp")


class CohortResponse(BaseModel):
    cohorts: list[Cohort] = Field(..., description="List of cohort summaries")
    generated_at: datetime = Field(..., description="Timestamp when the response was generated")


@router.get("/axis/model-version-cohort", response_model=CohortResponse)
def get_axis_model_version_cohort_endpoint(db: Session = Depends(get_session)) -> CohortResponse:
    """
    Return aggregated cohort statistics grouped by decision_rule_version and model_version.
    """
    raw_cohorts = axis_model_version_cohort(db)

    cohorts = [
        Cohort(
            decision_rule_version=item["decision_rule_version"],
            model_version=item["model_version"],
            rows=item["rows"],
            servers=item["servers"],
            mean_p_top=item["mean_p_top"],
            mean_p_critical=item["mean_p_critical"],
            escalated=item["escalated"],
            first_scored_at=item["first_scored_at"],
            last_scored_at=item["last_scored_at"],
        )
        for item in raw_cohorts
    ]

    return CohortResponse(cohorts=cohorts, generated_at=datetime.utcnow())
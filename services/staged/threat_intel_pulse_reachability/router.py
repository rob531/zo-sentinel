"""router.py -- the service's HTTP surface (one concern, one file).

Thin wrapper that injects the real Session via Depends(get_session) and
delegates the heavy lifting to ``services.staged.threat_intel_pulse_reachability.logic``.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_pulse_reachability

router = APIRouter(prefix="/api", tags=["threat_intel_pulse_reachability"])


class PulseInfo(BaseModel):
    pulse_id: str = Field(..., description="Identifier of the pulse")
    pulse_name: str | None = Field(None, description="Human‑readable name")
    indicator_count: int = Field(..., description="Number of distinct indicators")
    indicator_types: list[str] = Field(..., description="Distinct indicator types")
    is_aggregator: bool = Field(..., description="Whether the pulse is an aggregator")
    pulse_created: str | None = Field(
        None, description="Earliest creation timestamp of the pulse"
    )
    last_fetched_at: str | None = Field(
        None, description="Most recent fetch timestamp of any indicator"
    )
    matched_servers: int = Field(..., description="How many registry servers are reached")
    sample_indicators: list[str] = Field(
        default_factory=list, description="Sample indicator values"
    )


class Totals(BaseModel):
    pulses: int = Field(..., description="Total number of pulses")
    indicators: int = Field(..., description="Total number of indicators across all pulses")
    aggregators: int = Field(..., description="Number of aggregator pulses")


class ReachabilityResponse(BaseModel):
    generated_at: str = Field(..., description="ISO‑8601 timestamp of response generation")
    pulses: list[PulseInfo] = Field(..., description="Aggregated pulse data")
    totals: Totals = Field(..., description="Overall totals")


@router.get("/threat-intel/pulses", response_model=ReachabilityResponse)
def get_threat_intel_pulses(db: Session = Depends(get_session)) -> ReachabilityResponse:
    """Return aggregated pulse reachability information."""
    payload = get_pulse_reachability(db)
    return ReachabilityResponse(**payload)
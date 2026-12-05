"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra‑service imports are RELATIVE (`from .logic import …`) so the module
works identically at services.staged.<name> and services.active.<name> –
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import Optional, Dict, List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# The pure‑query layer that actually talks to the DB.
# It must return a mapping compatible with the response model below.
from .logic import list_indicator_attributions

router = APIRouter(prefix="/api", tags=["threat_intel_indicator_attribution"])


class IndicatorItem(BaseModel):
    indicator_type: str
    indicator_value: str
    pulse_name: Optional[str] = None
    pulse_created: Optional[str] = None
    source: str
    source_url: str
    is_aggregator: bool
    server_id: str
    server_name: Optional[str] = None
    risk_tier: Optional[str] = None
    verdict: Optional[str] = None
    match_basis: str
    match_confidence: float
    linked_at: str


class AggCounts(BaseModel):
    by_indicator_type: Dict[str, int] = Field(default_factory=dict)
    by_risk_tier: Dict[str, int] = Field(default_factory=dict)


class IndicatorAttributionResponse(BaseModel):
    total: int
    items: List[IndicatorItem]
    agg: AggCounts


@router.get(
    "/threat-intel/indicators",
    response_model=IndicatorAttributionResponse,
    summary="List threat‑intel indicator attributions",
)
def get_indicator_attributions(
    indicator_type: Optional[str] = Query(
        default=None,
        description="Filter by indicator type (ipv4, domain, url, hash, cve, email)",
    ),
    server_id: Optional[str] = Query(
        default=None,
        description="Filter by server identifier",
    ),
    limit: int = Query(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of items to return",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of items to skip before starting collection",
    ),
    db: Session = Depends(get_session),
) -> IndicatorAttributionResponse:
    """
    Retrieve a paginated list of threat‑intel indicators together with the
    servers they are linked to.  The heavy lifting is performed in
    `services.staged.threat_intel_indicator_attribution.logic.list_indicator_attributions`.
    """
    result = list_indicator_attributions(
        db,
        indicator_type=indicator_type,
        server_id=server_id,
        limit=limit,
        offset=offset,
    )
    # `list_indicator_attributions` is expected to return a dict with keys:
    #   total (int), items (list[dict]), agg (dict with the two sub‑dicts).
    return IndicatorAttributionResponse(**result)
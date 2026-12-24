"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mount generation. Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import axis_model_version_distribution

router = APIRouter(prefix="/api", tags=["axis_model_version_distribution"])


class AxisVersionMix(BaseModel):
    axis_name: str
    model_version: str
    row_count: int
    avg_p_top: float | None


class DistinctAdaptersPerAxis(BaseModel):
    axis_name: str
    distinct_adapter_sha256_count: int


class AxisModelVersionDistributionResponse(BaseModel):
    generated_at: datetime
    axis_version_mix: list[AxisVersionMix]
    distinct_adapters_per_axis: list[DistinctAdaptersPerAxis]


@router.get(
    "/axis/model-version-distribution",
    response_model=AxisModelVersionDistributionResponse,
)
def get_axis_model_version_distribution(
    db: Session = Depends(get_session),
) -> AxisModelVersionDistributionResponse:
    result = axis_model_version_distribution(db)
    return AxisModelVersionDistributionResponse.model_validate(result)
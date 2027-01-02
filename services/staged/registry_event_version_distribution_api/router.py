"""HTTP surface for registry event version distribution."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import event_version_distribution

router = APIRouter(
    prefix="/api/registry",
    tags=["registry"],
)


class RegistryVersionDistribution(BaseModel):
    registry_name: str
    event_count: int
    distinct_servers: int
    distinct_packages: int
    top_version: str | None
    top_version_share: float
    recent_30d_count: int
    older_count: int
    distinct_hosts: int


class RegistryEventVersionDistributionResponse(BaseModel):
    registries: list[RegistryVersionDistribution]
    total_events: int
    generated_at: datetime


@router.get(
    "/event-version-distribution",
    response_model=RegistryEventVersionDistributionResponse,
)
def get_event_version_distribution(
    db: Session = Depends(get_session),
) -> RegistryEventVersionDistributionResponse:
    payload = event_version_distribution(db)
    return RegistryEventVersionDistributionResponse.model_validate(payload)
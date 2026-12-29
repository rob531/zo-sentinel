"""HTTP surface for registry event published-lag metrics."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import published_lag_summary

router = APIRouter(
    prefix="/api/registry/events",
    tags=["registry-events"],
)


class RegistryPublishedLag(BaseModel):
    registry_name: str
    event_count: int
    distinct_servers: int
    median_lag_hours: float
    p90_lag_hours: float
    negative_lag_count: int


class PublishedLagResponse(BaseModel):
    registries: list[RegistryPublishedLag]
    worst_registry: str | None = None
    generated_at: datetime


@router.get("/published-lag", response_model=PublishedLagResponse)
def get_published_lag(db: Session = Depends(get_session)) -> PublishedLagResponse:
    return PublishedLagResponse(**published_lag_summary(db))
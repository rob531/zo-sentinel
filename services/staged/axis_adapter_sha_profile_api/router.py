"""router.py -- the service's HTTP surface.

Exposes the axis adapter SHA profile endpoint using the real application
Session and delegating data access to the service logic module.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import adapter_sha_profile

router = APIRouter(prefix="/api", tags=["axis-adapter-sha-profile"])


class AdapterProfile(BaseModel):
    adapter_sha256: str
    rows: int
    first_scored_at: str | None = None
    last_scored_at: str | None = None


class AxisAdapterShaProfileResponse(BaseModel):
    axis_name: str
    total_rows: int
    distinct_adapters: int
    adapters: list[AdapterProfile]
    generated_at: str


@router.get(
    "/axis/adapter-sha-profile",
    response_model=AxisAdapterShaProfileResponse,
)
def get_axis_adapter_sha_profile(
    axis_name: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> AxisAdapterShaProfileResponse:
    profile: dict[str, Any] = adapter_sha_profile(db, axis_name)
    profile["generated_at"] = datetime.now(timezone.utc).isoformat()
    return AxisAdapterShaProfileResponse.model_validate(profile)
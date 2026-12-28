"""HTTP surface for API key rotation-age reporting."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import api_keys_rotation_age

router = APIRouter(prefix="/api", tags=["apikeys"])


class DuplicateLabelResponse(BaseModel):
    label: str
    count: int


class ApiKeysRotationAgeResponse(BaseModel):
    total: int
    orgs: int
    created_30d: int
    created_90d: int
    oldest_age_days: int
    duplicate_labels: list[DuplicateLabelResponse]


@router.get(
    "/apikeys/rotation",
    response_model=ApiKeysRotationAgeResponse,
)
def get_api_keys_rotation_age(
    db: Session = Depends(get_session),
    now: datetime | None = None,
) -> ApiKeysRotationAgeResponse:
    effective_now = now if now is not None else datetime.now(timezone.utc)
    result = api_keys_rotation_age(db, now=effective_now)
    return ApiKeysRotationAgeResponse(**result)
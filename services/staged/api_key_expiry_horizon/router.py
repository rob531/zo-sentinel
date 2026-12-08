"""HTTP surface for API key expiry horizon reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_expiry_horizon

router = APIRouter(prefix="/api", tags=["api-key-expiry-horizon"])


class ExpiryHorizonSummary(BaseModel):
    total: int
    expired: int
    due_soon: int
    current: int


class ApiKeyExpiryHorizonItem(BaseModel):
    id: str
    label: str
    created_at: str
    age_days: int
    days_to_expiry: int
    state: str


class ApiKeyExpiryHorizonResponse(BaseModel):
    org_id: str
    rotation_days: int
    generated_at: str
    summary: ExpiryHorizonSummary
    keys: list[ApiKeyExpiryHorizonItem]


@router.get(
    "/orgs/{org_id}/api-keys/expiry-horizon",
    response_model=ApiKeyExpiryHorizonResponse,
)
def get_api_key_expiry_horizon(
    org_id: str,
    db: Session = Depends(get_session),
) -> ApiKeyExpiryHorizonResponse:
    result = get_expiry_horizon(db, org_id)
    return ApiKeyExpiryHorizonResponse.model_validate(result)
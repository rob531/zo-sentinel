"""HTTP surface for the API key lifecycle report."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import api_key_lifecycle_report

router = APIRouter(prefix="/api", tags=["api_key_lifecycle_report"])


class OrgApiKeyLifecycle(BaseModel):
    org_id: int
    org_name: str
    key_count: int
    oldest_key_created_at: datetime | None


class ApiKeyLifecycleResponse(BaseModel):
    generated_at: datetime
    orgs: list[OrgApiKeyLifecycle]
    stale_key_count: int
    orgs_without_keys: int


@router.get(
    "/api-keys/lifecycle",
    response_model=ApiKeyLifecycleResponse,
)
def get_api_key_lifecycle(
    db: Session = Depends(get_session),
) -> ApiKeyLifecycleResponse:
    return ApiKeyLifecycleResponse(**api_key_lifecycle_report(db))
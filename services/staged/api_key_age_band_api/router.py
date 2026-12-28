"""HTTP surface for the API key age-band report."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_api_key_age_band

router = APIRouter(prefix="/api", tags=["api-keys"])


class AgeBandCount(BaseModel):
    band: str
    count: int


class OrgAgeBand(BaseModel):
    org_id: int
    org_name: str | None = None
    total_keys: int
    oldest_created_at: datetime | None = None
    newest_created_at: datetime | None = None


class ApiKeyAgeBandResponse(BaseModel):
    total_keys: int
    orgs_with_keys: int
    bands: list[AgeBandCount]
    per_org: list[OrgAgeBand]


@router.get(
    "/api-keys/age-band",
    response_model=ApiKeyAgeBandResponse,
)
def get_api_key_age_band_report(
    db: Session = Depends(get_session),
) -> ApiKeyAgeBandResponse:
    report = get_api_key_age_band(db)
    return ApiKeyAgeBandResponse(
        total_keys=report["total_keys"],
        orgs_with_keys=report["orgs_with_keys"],
        bands=report["bands"],
        per_org=report["per_org"][:1000],
    )
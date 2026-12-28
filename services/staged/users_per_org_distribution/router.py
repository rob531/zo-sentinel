"""router.py -- the users-per-organization distribution HTTP surface."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User

from .logic import users_per_org_distribution

router = APIRouter(prefix="/api/reports/orgs", tags=["users-per-org"])


class TopOrgResponse(BaseModel):
    org_id: int
    org_name: str
    user_count: int
    role_counts: dict[str, int]
    oldest_user_created_at: datetime | None


class UsersPerOrgDistributionResponse(BaseModel):
    total_orgs: int
    total_users: int
    users_orphaned: int
    buckets: dict[str, int]
    top_orgs: list[TopOrgResponse]


@router.get(
    "/users-per-org",
    response_model=UsersPerOrgDistributionResponse,
)
def get_users_per_org_distribution(
    db: Session = Depends(get_session),
) -> UsersPerOrgDistributionResponse:
    result = users_per_org_distribution(db)
    return UsersPerOrgDistributionResponse(**result)
"""HTTP surface for role and organization distribution reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import role_distribution

router = APIRouter(prefix="/api", tags=["users"])


class RoleCount(BaseModel):
    role: str
    count: int


class OrganizationDistribution(BaseModel):
    org_id: str
    org_name: str | None
    count: int
    roles: dict[str, int]


class SyncSourceCount(BaseModel):
    source: str
    count: int


class DistributionTotals(BaseModel):
    users: int
    orgs: int


class RoleDistributionResponse(BaseModel):
    roles: list[RoleCount]
    orgs: list[OrganizationDistribution]
    sync_sources: list[SyncSourceCount]
    totals: DistributionTotals


@router.get(
    "/users/role-distribution",
    response_model=RoleDistributionResponse,
)
def get_role_distribution(
    db: Session = Depends(get_session),
) -> RoleDistributionResponse:
    return RoleDistributionResponse(**role_distribution(db))
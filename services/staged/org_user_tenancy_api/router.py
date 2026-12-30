"""HTTP surface for the organization/user tenancy API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import get_tenancy_rollup
except ImportError:
    try:
        from .logic import get_org_user_rollup as get_tenancy_rollup
    except ImportError:
        from .logic import get_org_user_tenancy_rollup as get_tenancy_rollup

router = APIRouter(prefix="/api", tags=["org_user_tenancy_api"])


class RoleCountsResponse(BaseModel):
    admin: int = 0
    analyst: int = 0
    viewer: int = 0
    other: int = 0


class OrgTenancyResponse(BaseModel):
    org_id: int
    org_name: str
    user_count: int
    role_counts: RoleCountsResponse
    orphan_user_count: int
    oldest_user_created_at: datetime | None
    newest_user_created_at: datetime | None


class TenancyResponse(BaseModel):
    generated_at: datetime
    total_orgs: int
    total_users: int
    orphan_user_count: int
    orgs: list[OrgTenancyResponse]


def _role_counts(value: Any) -> RoleCountsResponse:
    counts = value or {}
    return RoleCountsResponse(
        admin=int(counts.get("admin", 0)),
        analyst=int(counts.get("analyst", 0)),
        viewer=int(counts.get("viewer", 0)),
        other=int(counts.get("other", 0)),
    )


@router.get("/orgs/users", response_model=TenancyResponse)
def get_org_users_tenancy(db: Session = Depends(get_session)) -> TenancyResponse:
    rollup = get_tenancy_rollup(db)
    raw_orgs = rollup.get("orgs", [])

    orphan_count = int(rollup.get("orphan_user_count", 0))
    if not orphan_count:
        orphan_count = max(
            (int(org.get("orphan_user_count", 0)) for org in raw_orgs),
            default=0,
        )

    orgs = [
        OrgTenancyResponse(
            org_id=int(org["org_id"]),
            org_name=str(org["org_name"]),
            user_count=int(org.get("user_count", 0)),
            role_counts=_role_counts(org.get("role_counts")),
            orphan_user_count=int(org.get("orphan_user_count", orphan_count)),
            oldest_user_created_at=org.get("oldest_user_created_at"),
            newest_user_created_at=org.get("newest_user_created_at"),
        )
        for org in raw_orgs
    ]

    return TenancyResponse(
        generated_at=datetime.now(timezone.utc),
        total_orgs=int(rollup.get("total_orgs", len(orgs))),
        total_users=int(rollup.get("total_users", 0)),
        orphan_user_count=orphan_count,
        orgs=orgs,
    )
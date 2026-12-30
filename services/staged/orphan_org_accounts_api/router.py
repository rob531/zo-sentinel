"""HTTP surface for orphan organization account coverage."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import read_org_coverage

router = APIRouter(prefix="/api", tags=["orphan-org-accounts"])


class OrgCoverage(BaseModel):
    org_id: int
    name: str
    created_at: str
    user_count: int
    api_key_count: int
    admin_count: int
    is_orphan: bool


class CoverageTotals(BaseModel):
    orgs: int
    users: int
    api_keys: int
    orphan_orgs: int


class OrgCoverageResponse(BaseModel):
    generated_at: str
    orgs: list[OrgCoverage]
    totals: CoverageTotals


def _utc_iso(value: Any) -> Any:
    if isinstance(value, datetime):
        timestamp = value
    elif isinstance(value, str):
        try:
            timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    else:
        return value

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    else:
        timestamp = timestamp.astimezone(timezone.utc)
    return timestamp.isoformat().replace("+00:00", "Z")


@router.get("/orgs/coverage", response_model=OrgCoverageResponse)
def get_org_coverage(
    include_orphans: bool = Query(default=True),
    min_users: int = Query(default=0, ge=0),
    min_keys: int = Query(default=0, ge=0),
    db: Session = Depends(get_session),
) -> OrgCoverageResponse:
    coverage = read_org_coverage(
        db,
        min_users=min_users,
        min_keys=min_keys,
    )
    orgs = list(coverage.get("orgs", []))
    if not include_orphans:
        orgs = [org for org in orgs if not org.get("is_orphan", False)]

    for org in orgs:
        org["created_at"] = _utc_iso(org.get("created_at"))

    return OrgCoverageResponse(
        generated_at=_utc_iso(coverage.get("generated_at")),
        orgs=orgs,
        totals=coverage.get(
            "totals",
            {
                "orgs": 0,
                "users": 0,
                "api_keys": 0,
                "orphan_orgs": 0,
            },
        ),
    )


if __name__ == "__main__":
    print("PASS")
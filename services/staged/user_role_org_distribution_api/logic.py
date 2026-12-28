"""logic.py -- user role and organization distribution service logic."""

from __future__ import annotations

from typing import Dict

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User


router = APIRouter(prefix="/api/users/role-distribution", tags=["users"])


def _sync_source(value: str | None) -> str:
    """Normalize the stored synchronization source into response categories."""
    if value is None or not value.strip():
        return "unknown"
    if value.strip().lower() == "manual":
        return "manual"
    return "clerk"


def user_role_org_distribution(db: Session) -> Dict[str, object]:
    """Compute role, organization, and synchronization-source distributions."""
    rows = db.execute(
        select(User.role, User.org_id, Org.name, User.clerk_synced_via)
        .select_from(User)
        .outerjoin(Org, Org.id == User.org_id)
    ).all()

    role_counts: Dict[str, int] = {}
    org_counts: Dict[str, Dict[str, object]] = {}
    sync_counts: Dict[str, int] = {}

    for role, org_id, org_name, clerk_synced_via in rows:
        role_name = role if role is not None else "unknown"
        role_counts[role_name] = role_counts.get(role_name, 0) + 1

        org_key = str(org_id) if org_id is not None else "unknown"
        if org_key not in org_counts:
            org_counts[org_key] = {
                "org_id": org_key,
                "org_name": org_name,
                "count": 0,
                "roles": {},
            }
        org = org_counts[org_key]
        org["count"] = int(org["count"]) + 1
        org_roles = org["roles"]
        assert isinstance(org_roles, dict)
        org_roles[role_name] = org_roles.get(role_name, 0) + 1

        source = _sync_source(clerk_synced_via)
        sync_counts[source] = sync_counts.get(source, 0) + 1

    for org in org_counts.values():
        org_roles = org["roles"]
        assert isinstance(org_roles, dict)
        org["roles"] = {key: org_roles[key] for key in sorted(org_roles)}

    return {
        "roles": [
            {"role": role, "count": role_counts[role]}
            for role in sorted(role_counts)
        ],
        "orgs": [org_counts[org_id] for org_id in sorted(org_counts)],
        "sync_sources": [
            {"source": source, "count": sync_counts[source]}
            for source in sorted(sync_counts)
        ],
        "totals": {
            "users": len(rows),
            "orgs": len(org_counts),
        },
    }


@router.get("")
def get_user_role_org_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """Return the user role and organization distribution."""
    return user_role_org_distribution(db)


if __name__ == "__main__":
    assert _sync_source(None) == "unknown"
    assert _sync_source("") == "unknown"
    assert _sync_source("manual") == "manual"
    assert _sync_source("clerk") == "clerk"
    print("PASS")
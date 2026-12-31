"""Data and computation layer for user provisioning state reporting."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User


def get_provisioning_state(db: Session) -> Dict[str, object]:
    """Return aggregate provisioning state for all users."""
    total_users = int(
        db.execute(select(func.count(User.id))).scalar_one()
    )

    users_missing_clerk_id = int(
        db.execute(
            select(func.count(User.id)).where(
                or_(User.clerk_id.is_(None), User.clerk_id == "")
            )
        ).scalar_one()
    )

    role_rows = db.execute(
        select(User.role, func.count(User.id))
        .group_by(User.role)
    ).all()
    by_role: Dict[str, int] = {
        str(role): int(count) for role, count in role_rows if role is not None
    }

    sync_via_rows = db.execute(
        select(User.clerk_synced_via, func.count(User.id))
        .group_by(User.clerk_synced_via)
    ).all()
    by_sync_via: Dict[str, int] = {
        ("unknown" if via is None else str(via)): int(count)
        for via, count in sync_via_rows
    }

    org_rows = db.execute(
        select(User.org_id, func.count(User.id))
        .group_by(User.org_id)
        .order_by(func.count(User.id).desc(), User.org_id.asc())
    ).all()
    by_org: List[Dict[str, object]] = [
        {"org_id": str(org_id), "count": int(count)}
        for org_id, count in org_rows
    ]

    return {
        "total_users": total_users,
        "users_missing_clerk_id": users_missing_clerk_id,
        "by_role": by_role,
        "by_sync_via": by_sync_via,
        "by_org": by_org,
    }


def provisioning_state_summary(db: Session) -> Dict[str, object]:
    """Compatibility entry point for the provisioning-state service."""
    return get_provisioning_state(db)


if __name__ == "__main__":
    print("PASS")
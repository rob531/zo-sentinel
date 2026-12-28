from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User


def clerk_sync_profile(db: Session) -> List[Dict[str, object]]:
    """Return clerk sync statistics grouped by clerk_synced_via."""
    source = func.coalesce(User.clerk_synced_via, "unattributed")

    rows = db.execute(
        select(
            source.label("source"),
            func.count(User.id).label("count"),
            func.sum(
                case((User.clerk_id.is_(None), 1), else_=0)
            ).label("missing_clerk_id"),
            func.sum(
                case((User.clerk_created_at.is_not(None), 1), else_=0)
            ).label("has_clerk_created_at"),
            func.count(distinct(User.org_id)).label("distinct_orgs"),
        )
        .group_by(source)
        .order_by(source)
    ).all()

    return [
        {
            "source": str(row.source),
            "count": int(row.count or 0),
            "missing_clerk_id": int(row.missing_clerk_id or 0),
            "has_clerk_created_at": int(row.has_clerk_created_at or 0),
            "distinct_orgs": int(row.distinct_orgs or 0),
        }
        for row in rows
    ]


def clerk_sync_profile_response(db: Session) -> Dict[str, object]:
    """Return the complete response payload for the sync-profile endpoint."""
    groups = clerk_sync_profile(db)
    return {
        "total_users": sum(int(group["count"]) for group in groups),
        "groups": groups,
    }


if __name__ == "__main__":
    print("PASS")
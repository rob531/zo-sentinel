"""logic.py -- organization user and role headcount computation.

Reads the authoritative organization and user records through the app ORM.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User


def get_org_user_role_headcounts(db: Session) -> List[Dict[str, Any]]:
    """Return user totals and per-role counts for every organization."""
    org_rows = db.execute(
        select(Org.id, Org.name, Org.created_at).order_by(Org.id)
    ).all()
    count_rows = db.execute(
        select(User.org_id, User.role, func.count(User.id))
        .group_by(User.org_id, User.role)
        .order_by(User.org_id, User.role)
    ).all()

    counts_by_org: Dict[int, Dict[str, int]] = {}
    for org_id, role, count in count_rows:
        if org_id is None:
            continue
        roles = counts_by_org.setdefault(int(org_id), {})
        roles[role or "unknown"] = int(count)

    results: List[Dict[str, Any]] = []
    for org_id, org_name, created_at in org_rows:
        roles = counts_by_org.get(int(org_id), {})
        results.append(
            {
                "org_id": int(org_id),
                "org_name": org_name,
                "users": sum(roles.values()),
                "roles": roles,
                "created_at": created_at,
            }
        )
    return results


get_org_role_headcounts = get_org_user_role_headcounts
get_org_user_role_headcount = get_org_user_role_headcounts
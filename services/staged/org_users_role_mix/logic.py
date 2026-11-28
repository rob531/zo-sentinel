"""logic.py -- data/computation for the org_users_role_mix service.

Provides a single pure function that, given a SQLAlchemy Session, returns a
list of dictionaries describing each organisation (and an “unassigned”
bucket) with user counts, role breakdowns, API‑key counts and distinct role
counts. Mirrors the style of services/_exemplar/logic.py.
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ApiKey, Org, User


def get_org_user_role_mix(db: Session) -> List[Dict[str, Any]]:
    """Return per‑org usage statistics.

    Each dict contains:
        org_id: int | str               # organisation primary key or "__unassigned__"
        org_name: str | None            # name or None for the unassigned bucket
        created_at: Any                 # timestamp from Org (None for unassigned)
        user_count: int
        role_counts: Dict[str, int]     # role → count
        distinct_role_count: int
        api_key_count: int
    The list is sorted by ``user_count`` descending then ``org_id``.
    """
    # ------------------------------------------------------------------
    # 1. Base aggregation: users and api keys per organisation (left joins)
    # ------------------------------------------------------------------
    base_stmt = (
        select(
            Org.id.label("org_id"),
            Org.name.label("org_name"),
            Org.created_at.label("created_at"),
            func.count(User.id).label("user_count"),
            func.count(ApiKey.id).label("api_key_count"),
        )
        .select_from(Org)
        .outerjoin(User, User.org_id == Org.id)
        .outerjoin(ApiKey, ApiKey.org_id == Org.id)
        .group_by(Org.id, Org.name, Org.created_at)
    )
    base_rows = db.execute(base_stmt).all()

    # ------------------------------------------------------------------
    # 2. Role breakdown per organisation (including unassigned)
    # ------------------------------------------------------------------
    role_stmt = (
        select(
            User.org_id.label("org_id"),
            User.role.label("role"),
            func.count(User.id).label("cnt"),
        )
        .group_by(User.org_id, User.role)
    )
    role_rows = db.execute(role_stmt).all()

    # Map org_id → {role: count}
    role_map: Dict[Any, Dict[str, int]] = {}
    for org_id, role, cnt in role_rows:
        role_map.setdefault(org_id, {})[role] = int(cnt)

    # ------------------------------------------------------------------
    # 3. Unassigned users (org_id that does not exist in Org)
    # ------------------------------------------------------------------
    org_ids_subq = select(Org.id)
    unassigned_user_cnt_stmt = (
        select(func.count())
        .select_from(User)
        .where(~User.org_id.in_(org_ids_subq))
    )
    unassigned_user_cnt = int(db.execute(unassigned_user_cnt_stmt).scalar_one())

    unassigned_role_stmt = (
        select(User.role.label("role"), func.count(User.id).label("cnt"))
        .where(~User.org_id.in_(org_ids_subq))
        .group_by(User.role)
    )
    unassigned_role_rows = db.execute(unassigned_role_stmt).all()
    unassigned_role_counts: Dict[str, int] = {
        role: int(cnt) for role, cnt in unassigned_role_rows
    }

    # ------------------------------------------------------------------
    # 4. Assemble result rows
    # ------------------------------------------------------------------
    result: List[Dict[str, Any]] = []

    for row in base_rows:
        org_id = row.org_id
        rc = role_map.get(org_id, {})
        result.append(
            {
                "org_id": org_id,
                "org_name": row.org_name,
                "created_at": row.created_at,
                "user_count": int(row.user_count),
                "role_counts": rc,
                "distinct_role_count": len(rc),
                "api_key_count": int(row.api_key_count),
            }
        )

    # Add the unassigned bucket
    result.append(
        {
            "org_id": "__unassigned__",
            "org_name": None,
            "created_at": None,
            "user_count": unassigned_user_cnt,
            "role_counts": unassigned_role_counts,
            "distinct_role_count": len(unassigned_role_counts),
            "api_key_count": 0,
        }
    )

    # ------------------------------------------------------------------
    # 5. Sort as required
    # ------------------------------------------------------------------
    result.sort(key=lambda r: (-r["user_count"], r["org_id"]))

    return result
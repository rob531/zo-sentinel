"""logic.py -- identity rule distribution computation over the real data layer."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ServerIdentity


def get_identity_rule_distribution(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Build the read-only identity rule distribution for the real registry."""
    rule = func.coalesce(ServerIdentity.rule, "unknown")
    identity_class = func.coalesce(ServerIdentity.identity_class, "unknown")

    total_rows = int(
        db.execute(select(func.count()).select_from(ServerIdentity)).scalar() or 0
    )
    distinct_rules = int(
        db.execute(
            select(func.count(func.distinct(rule))).select_from(ServerIdentity)
        ).scalar()
        or 0
    )

    rule_rows = db.execute(
        select(
            rule.label("rule"),
            func.count().label("count"),
            func.count(func.distinct(ServerIdentity.canonical_server_id)).label(
                "distinct_canonical"
            ),
            func.max(ServerIdentity.set_at).label("last_set_at"),
        )
        .select_from(ServerIdentity)
        .group_by(rule)
        .order_by(func.count().desc(), rule.asc())
        .limit(max(0, int(limit)))
    ).all()

    class_rows = db.execute(
        select(identity_class.label("identity_class"), func.count().label("count"))
        .select_from(ServerIdentity)
        .group_by(identity_class)
        .order_by(identity_class.asc())
    ).all()

    collision_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id.label("canonical_server_id"),
            func.count(func.distinct(ServerIdentity.server_id)).label("members"),
        )
        .select_from(ServerIdentity)
        .group_by(ServerIdentity.canonical_server_id)
        .having(func.count(func.distinct(ServerIdentity.server_id)) > 1)
        .order_by(
            func.count(func.distinct(ServerIdentity.server_id)).desc(),
            ServerIdentity.canonical_server_id.asc(),
        )
        .limit(20)
    ).all()

    by_rule: List[Dict[str, Any]] = []
    for row in rule_rows:
        last_set_at: str | None = (
            row.last_set_at.isoformat()
            if isinstance(row.last_set_at, datetime)
            else None
        )
        by_rule.append(
            {
                "rule": str(row.rule),
                "count": int(row.count),
                "distinct_canonical": int(row.distinct_canonical),
                "last_set_at": last_set_at,
            }
        )

    by_class = [
        {
            "identity_class": str(row.identity_class),
            "count": int(row.count),
        }
        for row in class_rows
    ]

    canonical_collisions = [
        {
            "canonical_server_id": str(row.canonical_server_id),
            "members": int(row.members),
        }
        for row in collision_rows
    ]

    return {
        "total_rows": total_rows,
        "distinct_rules": distinct_rules,
        "by_rule": by_rule,
        "by_class": by_class,
        "canonical_collisions": canonical_collisions,
    }


def identity_rule_distribution(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Compatibility alias for the identity rule distribution computation."""
    return get_identity_rule_distribution(db, limit)


def build_identity_rule_distribution(
    db: Session, limit: int = 50
) -> Dict[str, Any]:
    """Compatibility alias for the identity rule distribution computation."""
    return get_identity_rule_distribution(db, limit)
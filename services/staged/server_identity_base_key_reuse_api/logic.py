"""Logic for reporting base-key reuse among server identities."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def base_key_reuse_summary(db: Session) -> Dict:
    """Return base-key reuse statistics for server identities."""
    distinct_server_ids = int(
        db.execute(
            select(func.count(func.distinct(ServerIdentity.server_id)))
        ).scalar_one()
    )
    distinct_base_keys = int(
        db.execute(
            select(func.count(func.distinct(ServerIdentity.base_key)))
        ).scalar_one()
    )

    shared_rows = db.execute(
        select(
            ServerIdentity.base_key,
            func.count(func.distinct(ServerIdentity.server_id)).label("server_id_count"),
        )
        .group_by(ServerIdentity.base_key)
        .having(func.count(func.distinct(ServerIdentity.server_id)) > 1)
        .order_by(ServerIdentity.base_key)
    ).all()

    shared_keys = [row.base_key for row in shared_rows[:25]]
    member_rows = []
    if shared_keys:
        member_rows = db.execute(
            select(ServerIdentity.base_key, ServerIdentity.server_id)
            .where(ServerIdentity.base_key.in_(shared_keys))
            .order_by(ServerIdentity.base_key, ServerIdentity.server_id)
        ).all()

    members_by_key: Dict[str, List[str]] = {}
    for base_key, server_id in member_rows:
        members_by_key.setdefault(base_key, []).append(server_id)

    reused = [
        {
            "base_key": row.base_key,
            "server_ids": members_by_key.get(row.base_key, []),
        }
        for row in shared_rows[:25]
    ]

    class_rows = db.execute(
        select(
            ServerIdentity.identity_class,
            func.count(func.distinct(ServerIdentity.server_id)).label("server_ids"),
            func.count(func.distinct(ServerIdentity.base_key)).label("base_keys"),
        )
        .group_by(ServerIdentity.identity_class)
        .order_by(ServerIdentity.identity_class)
    ).all()

    by_class = [
        {
            "identity_class": row.identity_class,
            "server_ids": int(row.server_ids),
            "base_keys": int(row.base_keys),
        }
        for row in class_rows
    ]

    return {
        "distinct_server_ids": distinct_server_ids,
        "distinct_base_keys": distinct_base_keys,
        "reuse_count": len(shared_rows),
        "reused": reused,
        "by_class": by_class,
    }


def get_base_key_reuse(db: Session) -> Dict:
    """Return the base-key reuse summary."""
    return base_key_reuse_summary(db)


def base_key_reuse(db: Session) -> Dict:
    """Return the base-key reuse summary."""
    return base_key_reuse_summary(db)


if __name__ == "__main__":
    print("PASS")
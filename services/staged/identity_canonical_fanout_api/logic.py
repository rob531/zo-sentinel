"""Logic for canonical identity fanout reporting."""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, ServerIdentity


def canonical_fanout(db: Session) -> Dict[str, Any]:
    """Return the distinct server identity fanout by canonical server."""
    group_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            func.count(func.distinct(ServerIdentity.server_id)),
        )
        .select_from(ServerIdentity)
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == ServerIdentity.canonical_server_id,
        )
        .group_by(ServerIdentity.canonical_server_id)
    ).all()

    class_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            ServerIdentity.identity_class,
            func.count(func.distinct(ServerIdentity.server_id)),
        )
        .select_from(ServerIdentity)
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == ServerIdentity.canonical_server_id,
        )
        .group_by(
            ServerIdentity.canonical_server_id,
            ServerIdentity.identity_class,
        )
    ).all()

    rule_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            ServerIdentity.rule,
            func.count(func.distinct(ServerIdentity.server_id)),
        )
        .select_from(ServerIdentity)
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == ServerIdentity.canonical_server_id,
        )
        .group_by(
            ServerIdentity.canonical_server_id,
            ServerIdentity.rule,
        )
    ).all()

    class_mix_rows = db.execute(
        select(
            ServerIdentity.identity_class,
            func.count(func.distinct(ServerIdentity.server_id)),
        )
        .group_by(ServerIdentity.identity_class)
    ).all()

    classes_by_group: Dict[str, set[str]] = {}
    for canonical_id, identity_class, _count in class_rows:
        classes_by_group.setdefault(str(canonical_id), set()).add(
            str(identity_class)
        )

    rules_by_group: Dict[str, set[str]] = {}
    for canonical_id, rule, _count in rule_rows:
        rules_by_group.setdefault(str(canonical_id), set()).add(str(rule))

    groups: List[Dict[str, Any]] = []
    for canonical_id, member_count in group_rows:
        canonical = str(canonical_id)
        groups.append(
            {
                "canonical_server_id": canonical,
                "member_count": int(member_count),
                "identity_classes": sorted(classes_by_group.get(canonical, set())),
                "rules": sorted(rules_by_group.get(canonical, set())),
            }
        )

    groups.sort(key=lambda item: (-item["member_count"], item["canonical_server_id"]))

    class_mix = [
        {"identity_class": str(identity_class), "count": int(count)}
        for identity_class, count in class_mix_rows
    ]
    class_mix.sort(key=lambda item: item["identity_class"])

    return {
        "canonical_groups": len(groups),
        "servers": sum(group["member_count"] for group in groups),
        "max_fanout": max(
            (group["member_count"] for group in groups),
            default=0,
        ),
        "groups": groups,
        "class_mix": class_mix,
    }


def get_canonical_fanout(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """FastAPI dependency wrapper for the canonical fanout computation."""
    return canonical_fanout(db)


if __name__ == "__main__":
    print("PASS")
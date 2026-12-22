"""logic.py -- identity classification and collision computation for server identities."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def load_server_identity_rows(db: Session) -> List[Dict[str, Any]]:
    """Load identity rows from the real server_identity table."""
    result = db.execute(
        select(
            ServerIdentity.server_id,
            ServerIdentity.base_key,
            ServerIdentity.identity_key,
            ServerIdentity.identity_class,
            ServerIdentity.canonical_server_id,
            ServerIdentity.rule,
            ServerIdentity.set_at,
            ServerIdentity.updated_at,
        )
    )
    return [dict(row) for row in result.mappings().all()]


def identity_class_mix(rows: list[dict]) -> dict:
    """Summarise identity classes and canonical-server collisions."""
    class_counts: Dict[str, int] = defaultdict(int)
    class_canonicals: Dict[str, set[str]] = defaultdict(set)
    canonical_members: Dict[str, List[str]] = defaultdict(list)
    canonical_seen: Dict[str, set[str]] = defaultdict(set)
    canonical_rules: Dict[str, str] = {}

    for row in rows:
        identity_class = str(row.get("identity_class") or "unknown")
        canonical_server_id = str(row.get("canonical_server_id") or "")
        server_id = str(row.get("server_id") or "")

        class_counts[identity_class] += 1
        class_canonicals[identity_class].add(canonical_server_id)

        members = canonical_members[canonical_server_id]
        if server_id not in canonical_seen[canonical_server_id]:
            canonical_seen[canonical_server_id].add(server_id)
            members.append(server_id)

        if canonical_server_id not in canonical_rules:
            rule = row.get("rule")
            canonical_rules[canonical_server_id] = str(rule) if rule is not None else ""

    by_class = [
        {
            "identity_class": identity_class,
            "identity_count": class_counts[identity_class],
            "distinct_canonical": len(class_canonicals[identity_class]),
        }
        for identity_class in sorted(
            class_counts,
            key=lambda value: (-class_counts[value], value),
        )
    ]

    collisions = []
    for canonical_server_id, members in canonical_members.items():
        if len(members) <= 1:
            continue
        collisions.append(
            {
                "canonical_server_id": canonical_server_id,
                "member_count": len(members),
                "member_server_ids": members[:10],
                "rule": canonical_rules.get(canonical_server_id, ""),
            }
        )

    collisions.sort(
        key=lambda item: (-item["member_count"], item["canonical_server_id"])
    )

    return {
        "total_identities": len(rows),
        "by_class": by_class,
        "top_collisions": collisions[:25],
    }


if __name__ == "__main__":
    test_rows: list[dict] = [
        {
            "server_id": "server-a",
            "base_key": "base-a",
            "identity_key": "key-a",
            "identity_class": "canonical",
            "canonical_server_id": "canon-1",
            "rule": "shared-base",
            "set_at": None,
            "updated_at": None,
        },
        {
            "server_id": "server-b",
            "base_key": "base-b",
            "identity_key": "key-b",
            "identity_class": "alias",
            "canonical_server_id": "canon-1",
            "rule": "shared-base",
            "set_at": None,
            "updated_at": None,
        },
        {
            "server_id": "server-c",
            "base_key": "base-c",
            "identity_key": "key-c",
            "identity_class": "resolved-unique",
            "canonical_server_id": "canon-2",
            "rule": "unique",
            "set_at": None,
            "updated_at": None,
        },
        {
            "server_id": "server-d",
            "base_key": "base-d",
            "identity_key": "key-d",
            "identity_class": "resolved-unique",
            "canonical_server_id": "canon-3",
            "rule": "unique",
            "set_at": None,
            "updated_at": None,
        },
        {
            "server_id": "server-e",
            "base_key": "base-e",
            "identity_key": "key-e",
            "identity_class": "canonical",
            "canonical_server_id": "canon-4",
            "rule": "unique",
            "set_at": None,
            "updated_at": None,
        },
    ]

    result = identity_class_mix(test_rows)
    assert result["total_identities"] == 5
    assert len(result["top_collisions"]) == 1
    assert result["top_collisions"][0]["member_count"] == 2
    assert result["top_collisions"][0]["canonical_server_id"] == "canon-1"
    assert sum(item["identity_count"] for item in result["by_class"]) == 5
    print("PASS")
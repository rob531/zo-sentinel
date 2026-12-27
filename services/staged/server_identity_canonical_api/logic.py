"""Logic for canonical server-identity grouping using the real app data layer."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ServerIdentity


def _identity_groups(
    rows: Iterable[ServerIdentity],
    identity_class: Optional[str] = None,
) -> List[Dict[str, Any]]:
    groups: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        if identity_class is not None and row.identity_class != identity_class:
            continue

        canonical = row.canonical_server_id
        group = groups.setdefault(
            canonical,
            {
                "canonical_server_id": canonical,
                "members": set(),
                "classes": set(),
                "rules": set(),
                "first_set_at": None,
            },
        )
        group["members"].add(row.server_id)
        group["classes"].add(row.identity_class)
        group["rules"].add(row.rule)

        if row.set_at is not None:
            current = group["first_set_at"]
            if current is None or row.set_at < current:
                group["first_set_at"] = row.set_at

    result: List[Dict[str, Any]] = []
    for canonical in sorted(groups):
        group = groups[canonical]
        members = sorted(group["members"])
        result.append(
            {
                "canonical_server_id": canonical,
                "members": members,
                "member_count": len(members),
                "classes": sorted(group["classes"]),
                "rules": sorted(group["rules"]),
                "first_set_at": group["first_set_at"],
            }
        )
    return result


def canonical_identity_mapping(
    db: Session,
    identity_class: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return canonical-identity groups from the authoritative app database."""
    statement = select(ServerIdentity)
    if identity_class is not None:
        statement = statement.where(ServerIdentity.identity_class == identity_class)

    rows = db.execute(statement).scalars().all()
    return _identity_groups(rows, identity_class)


def canonical_identity_groups(
    db: Session,
    identity_class: Optional[str] = None,
) -> List[Dict[str, Any]]:
    return canonical_identity_mapping(db, identity_class)


def get_canonical_identity_mapping(
    db: Session,
    identity_class: Optional[str] = None,
) -> List[Dict[str, Any]]:
    return canonical_identity_mapping(db, identity_class)


def canonical_identity_map(
    db: Session,
    identity_class: Optional[str] = None,
) -> List[Dict[str, Any]]:
    return canonical_identity_mapping(db, identity_class)


if __name__ == "__main__":
    from datetime import timezone

    now = datetime.now(timezone.utc)
    fixtures = [
        ServerIdentity(
            server_id="server-a",
            base_key="base-a",
            identity_key="alias-a",
            identity_class="alias",
            canonical_server_id="canonical-1",
            rule="alias_to_canonical",
            set_at=now,
        ),
        ServerIdentity(
            server_id="server-b",
            base_key="base-b",
            identity_key="fork-b",
            identity_class="fork",
            canonical_server_id="canonical-1",
            rule="fork_to_canonical",
            set_at=now,
        ),
        ServerIdentity(
            server_id="server-c",
            base_key="base-c",
            identity_key="rename-c",
            identity_class="rename",
            canonical_server_id="canonical-1",
            rule="rename_to_canonical",
            set_at=now,
        ),
        ServerIdentity(
            server_id="server-d",
            base_key="base-d",
            identity_key="alias-d",
            identity_class="alias",
            canonical_server_id="canonical-2",
            rule="alias_to_canonical",
            set_at=now,
        ),
    ]

    groups = _identity_groups(fixtures)
    assert len(groups) == 2
    assert groups[0]["canonical_server_id"] == "canonical-1"
    assert groups[0]["member_count"] == 3
    assert groups[0]["members"] == ["server-a", "server-b", "server-c"]
    assert groups[1]["member_count"] == 1

    alias_groups = _identity_groups(fixtures, "alias")
    assert len(alias_groups) == 2
    assert alias_groups[0]["members"] == ["server-a"]
    print("PASS")
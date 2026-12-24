"""logic.py -- identity canonical fanout computation over the real app data layer."""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ServerIdentity


def compute_canonical_fanout(conn: Session) -> List[Dict]:
    """Return the largest canonical identity groups and their member server IDs."""
    rows = conn.execute(select(ServerIdentity)).scalars().all()
    grouped: Dict[str, List[str]] = defaultdict(list)
    identity_metadata: Dict[str, Dict[str, str]] = {}

    for row in rows:
        canonical_server_id = row.canonical_server_id
        if canonical_server_id is None:
            continue
        canonical_server_id = str(canonical_server_id)
        grouped[canonical_server_id].append(str(row.server_id))
        identity_metadata.setdefault(
            canonical_server_id,
            {
                "identity_class": str(row.identity_class or "unknown"),
                "rule": str(row.rule or "unknown"),
            },
        )

    groups = []
    for canonical_server_id, members in grouped.items():
        metadata = identity_metadata[canonical_server_id]
        groups.append(
            {
                "canonical_server_id": canonical_server_id,
                "identity_class": metadata["identity_class"],
                "rule": metadata["rule"],
                "member_count": len(members),
                "members": sorted(members),
            }
        )

    groups.sort(key=lambda group: (-group["member_count"], group["canonical_server_id"]))
    return groups[:100]
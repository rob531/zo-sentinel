"""logic.py -- membership size distribution service data/computation layer."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Perspective, PerspectiveSnapshot


_BUCKETS: Tuple[Tuple[str, int, int], ...] = (
    ("0", 0, 0),
    ("1", 1, 1),
    ("2-5", 2, 5),
    ("6-20", 6, 20),
    ("21-100", 21, 100),
    ("100+", 101, 10**18),
)


def _membership_size(membership: Any) -> int:
    """Return the number of server IDs represented by a snapshot membership."""
    value = membership
    if isinstance(value, (str, bytes, bytearray)):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return 0

    if isinstance(value, dict):
        value = value.get("server_ids", [])
    if not isinstance(value, list):
        return 0
    return len(value)


def _bucket_for(size: int) -> str:
    for name, lower, upper in _BUCKETS:
        if lower <= size <= upper:
            return name
    return "100+"


def membership_size_distribution(db: Session) -> Dict[str, Any]:
    """Compute snapshot and server counts by membership size."""
    rows = db.execute(
        select(
            PerspectiveSnapshot.perspective_id,
            PerspectiveSnapshot.membership,
        )
        .join(Perspective, Perspective.id == PerspectiveSnapshot.perspective_id)
    ).all()

    counts: Dict[str, int] = {name: 0 for name, _, _ in _BUCKETS}
    servers_total = 0
    perspective_ids = set()

    for perspective_id, membership in rows:
        size = _membership_size(membership)
        counts[_bucket_for(size)] += 1
        servers_total += size
        perspective_ids.add(perspective_id)

    buckets: List[Dict[str, Any]] = [
        {
            "bucket": name,
            "snapshots": counts[name],
            "servers_total": servers_total_for_name,
        }
        for name, _, _ in _BUCKETS
        for servers_total_for_name in [
            sum(
                _membership_size(membership)
                for perspective_id, membership in rows
                if _bucket_for(_membership_size(membership)) == name
            )
        ]
    ]

    return {
        "buckets": buckets,
        "total_snapshots": len(rows),
        "total_perspectives": len(perspective_ids),
    }
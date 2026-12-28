"""logic.py -- the service's data/computation layer (one concern, one file).

The module reads the authoritative Perspective and PerspectiveSnapshot models
through the application's SQLAlchemy session. It performs no writes.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Perspective, PerspectiveSnapshot


def _decode_membership(value: Any) -> List[Any]:
    """Normalize a snapshot membership value to a list of server ids."""
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return [value]
    if not isinstance(value, (list, tuple, set)):
        return [value]

    # A membership is a set semantically, while retaining input order makes
    # added/removed results deterministic for the API consumer.
    result: List[Any] = []
    seen = set()
    for member in value:
        try:
            key = member if isinstance(member, (str, int, float, bool, type(None))) else json.dumps(member, sort_keys=True)
        except (TypeError, ValueError):
            key = repr(member)
        if key not in seen:
            seen.add(key)
            result.append(member)
    return result


def _snapshot_series(memberships: Iterable[Any]) -> List[Dict[str, Any]]:
    """Compute consecutive-snapshot membership changes."""
    series: List[Dict[str, Any]] = []
    previous: Optional[List[Any]] = None

    for membership in memberships:
        current = _decode_membership(membership)
        if previous is None:
            added: List[Any] = []
            removed: List[Any] = []
            retained = 0
        else:
            previous_set = set(previous)
            current_set = set(current)
            added = [member for member in current if member not in previous_set]
            removed = [member for member in previous if member not in current_set]
            retained = len(previous_set.intersection(current_set))

        series.append(
            {
                "member_count": len(current),
                "added": added,
                "removed": removed,
                "retained": retained,
            }
        )
        previous = current

    return series


def get_membership_churn(db: Session, perspective_id: Any) -> Optional[Dict[str, Any]]:
    """Return membership churn for a saved perspective, or None if absent."""
    perspective = db.execute(
        select(Perspective).where(Perspective.id == perspective_id)
    ).scalar_one_or_none()
    if perspective is None:
        return None

    snapshots = db.execute(
        select(PerspectiveSnapshot)
        .where(PerspectiveSnapshot.perspective_id == perspective_id)
        .order_by(PerspectiveSnapshot.taken_at, PerspectiveSnapshot.id)
    ).scalars().all()

    series = _snapshot_series(snapshot.membership for snapshot in snapshots)
    for snapshot, item in zip(snapshots, series):
        item["taken_at"] = snapshot.taken_at

    total_added = sum(len(item["added"]) for item in series)
    total_removed = sum(len(item["removed"]) for item in series)
    total_members_seen = sum(item["member_count"] for item in series)
    churn_rate = (total_added + total_removed) / max(1, total_members_seen)

    return {
        "perspective_id": perspective.id,
        "perspective_name": perspective.name,
        "snapshot_count": len(snapshots),
        "series": series,
        "summary": {
            "total_added": total_added,
            "total_removed": total_removed,
            "churn_rate": churn_rate,
        },
    }


# Names used by thin routers in the service family.
compute_membership_churn = get_membership_churn
get_perspective_membership_churn = get_membership_churn
perspective_membership_churn = get_membership_churn


if __name__ == "__main__":
    # The production data path is exercised by the service contract; this
    # module-level check verifies that the computation helper is importable.
    assert _decode_membership('["a", "b"]') == ["a", "b"]
    assert _snapshot_series([["a", "b"], ["a", "b", "c"], ["b", "c"]])[1]["added"] == ["c"]
    print("PASS")
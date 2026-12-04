"""logic.py -- data/computation for perspective_snapshot_staleness service.

Provides a pure aggregation function that can be exercised by the contract
without a live database, and a helper that queries the real ORM models.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective, PerspectiveEvent, PerspectiveSnapshot


def _now_utc() -> datetime:
    """Current UTC time with tzinfo."""
    return datetime.now(timezone.utc)


def aggregate_staleness(
    perspectives: List[Dict[str, Any]],
    snapshots: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    hours: int,
) -> Dict[str, Any]:
    """
    Pure aggregation of perspective snapshot staleness.

    Parameters
    ----------
    perspectives: list of dicts with keys ``id``, ``name``, ``org_id``, ``updated_at``.
    snapshots: list of dicts with keys ``perspective_id`` and ``taken_at`` (datetime).
    events: list of dicts with keys ``perspective_id``, ``seen`` (bool), ``change_type``.
    hours: staleness threshold.

    Returns
    -------
    dict matching the service response shape.
    """
    now = _now_utc()

    # Index snapshots by perspective_id → latest taken_at
    latest_snapshot: Dict[str, datetime] = {}
    for snap in snapshots:
        pid = snap["perspective_id"]
        taken = snap["taken_at"]
        if pid not in latest_snapshot or taken > latest_snapshot[pid]:
            latest_snapshot[pid] = taken

    # Count events per perspective and unseen events
    event_counts: Dict[str, int] = {}
    unseen_counts: Dict[str, int] = {}
    for ev in events:
        pid = ev["perspective_id"]
        event_counts[pid] = event_counts.get(pid, 0) + 1
        # unseen if seen == False; additional logic can be added for change_type
        if not ev.get("seen", True):
            unseen_counts[pid] = unseen_counts.get(pid, 0) + 1

    result_perspectives: List[Dict[str, Any]] = []
    for p in perspectives:
        pid = p["id"]
        last_snapshot_at = latest_snapshot.get(pid)
        if last_snapshot_at is not None:
            age = (now - last_snapshot_at).total_seconds() / 3600.0
            age_hours = round(age, 2)
            last_snapshot_iso = last_snapshot_at.isoformat()
        else:
            age_hours = None
            last_snapshot_iso = None

        stale = age_hours is None or (age_hours is not None and age_hours > hours)

        result_perspectives.append(
            {
                "perspective_id": pid,
                "name": p["name"],
                "last_snapshot_at": last_snapshot_iso,
                "age_hours": age_hours,
                "event_count": event_counts.get(pid, 0),
                "unseen_event_count": unseen_counts.get(pid, 0),
                "stale": stale,
            }
        )

    # Sorting: age_hours desc (nulls last), then perspective_id asc
    def sort_key(item: Dict[str, Any]) -> Any:
        # None should be treated as less than any number for descending order
        age = item["age_hours"]
        return (-(age if age is not None else -1e9), item["perspective_id"])

    result_perspectives.sort(key=sort_key)

    return {
        "hours": hours,
        "generated_at": now.isoformat(),
        "perspectives": result_perspectives,
    }


def fetch_snapshot_staleness(db: Session, hours: int = 168) -> Dict[str, Any]:
    """
    Query the real database and return the staleness aggregation.

    Parameters
    ----------
    db: SQLAlchemy Session.
    hours: staleness threshold (default 168).

    Returns
    -------
    dict matching the service response shape.
    """
    # Load perspectives
    perspective_rows = db.execute(
        select(
            Perspective.id,
            Perspective.name,
            Perspective.org_id,
            Perspective.updated_at,
        )
    ).all()
    perspectives = [
        {
            "id": row.id,
            "name": row.name,
            "org_id": row.org_id,
            "updated_at": row.updated_at,
        }
        for row in perspective_rows
    ]

    # Load latest snapshot per perspective
    snapshot_subq = (
        select(
            PerspectiveSnapshot.perspective_id,
            func.max(PerspectiveSnapshot.taken_at).label("taken_at"),
        )
        .group_by(PerspectiveSnapshot.perspective_id)
        .subquery()
    )
    snapshot_rows = db.execute(
        select(
            snapshot_subq.c.perspective_id,
            snapshot_subq.c.taken_at,
        )
    ).all()
    snapshots = [
        {"perspective_id": row.perspective_id, "taken_at": row.taken_at}
        for row in snapshot_rows
    ]

    # Load events
    event_rows = db.execute(
        select(
            PerspectiveEvent.perspective_id,
            PerspectiveEvent.seen,
            PerspectiveEvent.change_type,
        )
    ).all()
    events = [
        {
            "perspective_id": row.perspective_id,
            "seen": row.seen,
            "change_type": row.change_type,
        }
        for row in event_rows
    ]

    return aggregate_staleness(perspectives, snapshots, events, hours)


# --------------------------------------------------------------------------- #
# __main__ self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # Minimal in‑memory test exercising the pure function.
    from datetime import timedelta

    now = _now_utc()

    # Sample perspectives
    perspectives = [
        {
            "id": "p1",
            "name": "Recent Snapshot",
            "org_id": "org1",
            "updated_at": now - timedelta(hours=1),
        },
        {
            "id": "p2",
            "name": "No Snapshot",
            "org_id": "org1",
            "updated_at": now - timedelta(days=2),
        },
    ]

    # Snapshots: only for p1
    snapshots = [
        {
            "perspective_id": "p1",
            "taken_at": now - timedelta(hours=2),
        }
    ]

    # Events: one unseen for p2, two seen for p1
    events = [
        {
            "perspective_id": "p1",
            "seen": True,
            "change_type": "tier_change",
        },
        {
            "perspective_id": "p1",
            "seen": True,
            "change_type": "member_add",
        },
        {
            "perspective_id": "p2",
            "seen": False,
            "change_type": "tier_change",
        },
    ]

    result = aggregate_staleness(perspectives, snapshots, events, hours=24)

    # Assertions per acceptance criteria
    assert result["hours"] == 24
    assert isinstance(result["generated_at"], str)

    # Find the perspective entries
    p1_res = next(p for p in result["perspectives"] if p["perspective_id"] == "p1")
    p2_res = next(p for p in result["perspectives"] if p["perspective_id"] == "p2")

    # p2 has no snapshot → age_hours None, stale True
    assert p2_res["age_hours"] is None
    assert p2_res["stale"] is True
    # unseen_event_count matches seeded unseen event
    assert p2_res["unseen_event_count"] == 1

    # p1 age_hours should be ~2 (within rounding) and not stale
    assert isinstance(p1_res["age_hours"], float)
    assert p1_res["stale"] is False

    print("PASS")
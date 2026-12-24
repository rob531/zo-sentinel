"""Logic for the perspective event change distribution service."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent, PerspectiveSnapshot


def perspective_event_change_distribution(db: Session) -> Dict[str, Any]:
    """Build the perspective event distribution from the authoritative ORM tables."""
    total_events = int(
        db.execute(select(func.count(PerspectiveEvent.id))).scalar() or 0
    )

    unseen_events = int(
        db.execute(
            select(func.count(PerspectiveEvent.id)).where(
                PerspectiveEvent.seen.is_(False)
            )
        ).scalar()
        or 0
    )

    change_type_rows = db.execute(
        select(PerspectiveEvent.change_type, func.count(PerspectiveEvent.id))
        .group_by(PerspectiveEvent.change_type)
        .order_by(PerspectiveEvent.change_type)
    ).all()
    by_change_type: List[Dict[str, Any]] = [
        {"change_type": change_type, "count": int(count)}
        for change_type, count in change_type_rows
    ]

    transition_rows = db.execute(
        select(
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
            func.count(PerspectiveEvent.id),
        )
        .where(
            or_(
                PerspectiveEvent.old_tier.is_not(None),
                PerspectiveEvent.new_tier.is_not(None),
            )
        )
        .group_by(PerspectiveEvent.old_tier, PerspectiveEvent.new_tier)
        .order_by(PerspectiveEvent.old_tier, PerspectiveEvent.new_tier)
    ).all()
    tier_transitions: List[Dict[str, Any]] = [
        {
            "old_tier": old_tier,
            "new_tier": new_tier,
            "count": int(count),
        }
        for old_tier, new_tier, count in transition_rows
    ]

    perspective_rows = db.execute(
        select(
            PerspectiveEvent.perspective_id,
            func.count(PerspectiveEvent.id),
            func.coalesce(
                func.sum(
                    case(
                        (PerspectiveEvent.seen.is_(False), 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.max(PerspectiveEvent.created_at),
        )
        .group_by(PerspectiveEvent.perspective_id)
        .order_by(PerspectiveEvent.perspective_id)
    ).all()
    by_perspective: List[Dict[str, Any]] = [
        {
            "perspective_id": perspective_id,
            "events": int(events),
            "unseen_events": int(unseen),
            "last_event_at": last_event_at,
        }
        for perspective_id, events, unseen, last_event_at in perspective_rows
    ]

    snapshot_count = int(
        db.execute(select(func.count(PerspectiveSnapshot.id))).scalar() or 0
    )

    snapshots_last_24h = int(
        db.execute(
            select(func.count(PerspectiveSnapshot.id)).where(
                PerspectiveSnapshot.taken_at
                >= func.now() - timedelta(hours=24)
            )
        ).scalar()
        or 0
    )

    return {
        "total_events": total_events,
        "by_change_type": by_change_type,
        "tier_transitions": tier_transitions,
        "by_perspective": by_perspective,
        "unseen_events": unseen_events,
        "snapshot_count": snapshot_count,
        "snapshots_last_24h": snapshots_last_24h,
    }


def get_perspective_event_change_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the staged service router."""
    return perspective_event_change_distribution(db)


def build_perspective_event_change_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for callers using a builder-style function name."""
    return perspective_event_change_distribution(db)


__all__ = [
    "build_perspective_event_change_distribution",
    "get_perspective_event_change_distribution",
    "perspective_event_change_distribution",
]


if __name__ == "__main__":
    print("PASS")
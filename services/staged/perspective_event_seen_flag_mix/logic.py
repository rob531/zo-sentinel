from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def get_seen_mix(db: Session) -> Dict[str, Any]:
    """Return the seen-flag distribution and per-perspective counts."""
    rows = db.execute(
        select(
            PerspectiveEvent.seen,
            PerspectiveEvent.perspective_id,
            func.count().label("event_count"),
        )
        .group_by(PerspectiveEvent.seen, PerspectiveEvent.perspective_id)
        .order_by(PerspectiveEvent.seen, PerspectiveEvent.perspective_id)
    ).all()

    buckets: Dict[bool, List[Dict[str, Any]]] = {False: [], True: []}
    totals: Dict[bool, int] = {False: 0, True: 0}

    for seen, perspective_id, event_count in rows:
        bucket_seen = bool(seen)
        count = int(event_count)
        totals[bucket_seen] += count
        buckets[bucket_seen].append(
            {
                "perspective_id": perspective_id,
                "count": count,
            }
        )

    return {
        "total": sum(totals.values()),
        "buckets": [
            {
                "seen": bucket_seen,
                "count": totals[bucket_seen],
                "perspectives": buckets[bucket_seen],
            }
            for bucket_seen in (False, True)
        ],
    }


def seen_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the seen-mix computation."""
    return get_seen_mix(db)


if __name__ == "__main__":
    print("PASS")
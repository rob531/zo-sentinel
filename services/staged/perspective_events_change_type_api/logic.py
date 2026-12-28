"""logic.py -- data/computation for perspective_events_change_type_api.

Provides a pure function that aggregates PerspectiveEvent rows by change_type,
including per‑type transition counts. Mirrors the exemplar style: imports the
real app DB session and ORM models, performs SQLAlchemy ORM queries, and
contains a self‑test that runs against an in‑memory SQLite database.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def perspective_events_change_type(
    db: Session,
    *,
    perspective_id: Optional[int] = None,
    days: int = 90,
) -> Dict[str, Any]:
    """Aggregate PerspectiveEvent rows.

    Filters rows to the last ``days`` days (default 90) and optionally to a
    specific ``perspective_id``. Returns a mapping:

    {
        "total_events": int,
        "by_change_type": [
            {
                "change_type": str,
                "count": int,
                "transitions": [
                    {"old_tier": str | None, "new_tier": str | None, "count": int},
                    ...
                ],
            },
            ...
        ],
    }

    ``by_change_type`` is ordered by ``count`` descending; each ``transitions``
    list is also ordered by its ``count`` descending.
    """
    # Base filter: created_at within the window
    cutoff: datetime = datetime.utcnow() - timedelta(days=days)
    base_filter = PerspectiveEvent.created_at >= cutoff
    if perspective_id is not None:
        base_filter = base_filter & (PerspectiveEvent.perspective_id == perspective_id)

    # Total events
    total_stmt = select(func.count()).where(base_filter)
    total_events: int = db.execute(total_stmt).scalar_one()

    # Count per change_type
    ct_stmt = (
        select(PerspectiveEvent.change_type, func.count())
        .where(base_filter)
        .group_by(PerspectiveEvent.change_type)
    )
    ct_rows = db.execute(ct_stmt).all()

    # Transitions per change_type
    tr_stmt = (
        select(
            PerspectiveEvent.change_type,
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
            func.count(),
        )
        .where(base_filter)
        .group_by(
            PerspectiveEvent.change_type,
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
        )
    )
    tr_rows = db.execute(tr_stmt).all()

    # Assemble intermediate structures
    by_type: Dict[str, Dict[str, Any]] = {}
    for change_type, cnt in ct_rows:
        by_type[change_type] = {"change_type": change_type, "count": int(cnt), "transitions": []}

    for change_type, old_tier, new_tier, cnt in tr_rows:
        entry = by_type.get(change_type)
        if entry is None:
            # Should not happen, but guard against missing grouping
            entry = {"change_type": change_type, "count": 0, "transitions": []}
            by_type[change_type] = entry
        entry["transitions"].append(
            {
                "old_tier": old_tier,
                "new_tier": new_tier,
                "count": int(cnt),
            }
        )

    # Sort transitions within each change_type
    for entry in by_type.values():
        entry["transitions"].sort(key=lambda x: x["count"], reverse=True)

    # Build final ordered list
    ordered_by_type: List[Dict[str, Any]] = sorted(
        by_type.values(), key=lambda x: x["count"], reverse=True
    )

    return {"total_events": total_events, "by_change_type": ordered_by_type}


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # In‑memory SQLite engine
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Create tables for the models we use
    PerspectiveEvent.__table__.metadata.create_all(engine)

    # Seed data: 4 rows across 3 change_types and 2 distinct transitions
    now = datetime.utcnow()
    seed = [
        PerspectiveEvent(
            id=1,
            perspective_id=1,
            server_id=1,
            change_type="typeA",
            old_tier="low",
            new_tier="medium",
            seen=False,
            created_at=now,
        ),
        PerspectiveEvent(
            id=2,
            perspective_id=1,
            server_id=2,
            change_type="typeA",
            old_tier="low",
            new_tier="high",
            seen=False,
            created_at=now,
        ),
        PerspectiveEvent(
            id=3,
            perspective_id=2,
            server_id=3,
            change_type="typeB",
            old_tier="medium",
            new_tier="high",
            seen=False,
            created_at=now,
        ),
        PerspectiveEvent(
            id=4,
            perspective_id=2,
            server_id=4,
            change_type="typeC",
            old_tier="low",
            new_tier="low",
            seen=False,
            created_at=now,
        ),
    ]

    with SessionLocal() as db:
        db.add_all(seed)
        db.commit()

        result = perspective_events_change_type(db)

        assert result["total_events"] == 4, "total_events mismatch"
        top = result["by_change_type"][0]
        assert top["change_type"] == "typeA", "top change_type mismatch"
        assert top["count"] == 2, "top count mismatch"

    print("PASS")
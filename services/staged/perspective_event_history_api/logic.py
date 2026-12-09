"""logic.py -- data/computation layer for perspective_event_history_api.

Provides a pure function that queries the real app DB (SQLAlchemy ORM) for the
timeline of events belonging to a single perspective, limited to the last N
days. Mirrors the exemplar pattern.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Base, get_session
from app.models import Perspective, PerspectiveEvent


def get_perspective_event_history(
    db: Session, *, perspective_id: int, days: int
) -> Dict[str, Any]:
    """Return the event history for a perspective limited to the last *days*.

    The result shape matches the contract expected by the API router:

    {
        "perspective_id": int,
        "name": str,
        "days": int,
        "total": int,
        "events": [
            {
                "id": int,
                "server_id": int,
                "change_type": str,
                "old_tier": str | None,
                "new_tier": str | None,
                "seen": bool,
                "created_at": str,   # ISO‑8601 timestamp
            },
            ...
        ],
    }
    """
    # fetch the perspective (will raise if not found)
    perspective = db.get(Perspective, perspective_id)
    if perspective is None:
        raise ValueError(f"Perspective {perspective_id} not found")

    cutoff = datetime.utcnow() - timedelta(days=days)

    stmt = (
        select(PerspectiveEvent)
        .where(
            PerspectiveEvent.perspective_id == perspective_id,
            PerspectiveEvent.created_at >= cutoff,
        )
        .order_by(PerspectiveEvent.created_at.desc())
    )
    rows = db.execute(stmt).scalars().all()

    events: List[Dict[str, Any]] = []
    for ev in rows:
        events.append(
            {
                "id": ev.id,
                "server_id": ev.server_id,
                "change_type": ev.change_type,
                "old_tier": ev.old_tier,
                "new_tier": ev.new_tier,
                "seen": ev.seen,
                "created_at": ev.created_at.isoformat(),
            }
        )

    return {
        "perspective_id": perspective.id,
        "name": perspective.name,
        "days": days,
        "total": len(events),
        "events": events,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Build an in‑memory SQLite DB using the real declarative Base
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Create tables
    Base.metadata.create_all(engine)

    # Seed data
    db: Session = SessionLocal()
    try:
        # Org (required for FK)
        from app.models import Org

        org = Org(id=1, name="TestOrg")
        db.add(org)

        # Perspective
        perspective = Perspective(
            id=1,
            name="TestPerspective",
            created_by=1,
            description="test",
            facet_filters="{}",
            org_id=org.id,
        )
        db.add(perspective)

        now = datetime.utcnow()
        events = [
            PerspectiveEvent(
                id=1,
                perspective_id=perspective.id,
                server_id=101,
                change_type="UP",
                old_tier="low",
                new_tier="medium",
                seen=False,
                created_at=now - timedelta(hours=1),
            ),
            PerspectiveEvent(
                id=2,
                perspective_id=perspective.id,
                server_id=102,
                change_type="DOWN",
                old_tier="medium",
                new_tier="low",
                seen=False,
                created_at=now - timedelta(hours=2),
            ),
            PerspectiveEvent(
                id=3,
                perspective_id=perspective.id,
                server_id=103,
                change_type="OTHER",
                old_tier=None,
                new_tier=None,
                seen=False,
                created_at=now - timedelta(hours=3),
            ),
        ]
        db.add_all(events)
        db.commit()

        # Exercise the function
        result = get_perspective_event_history(
            db, perspective_id=perspective.id, days=7
        )

        assert result["total"] == 3, "expected three events"
        assert any(
            ev["old_tier"] != ev["new_tier"] for ev in result["events"]
        ), "expected at least one tier transition"

        print("PASS")
    finally:
        db.close()
"""Data and computation layer for perspective event transitions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def get_transition_data(db: Session, perspective_id: str) -> Dict[str, Any]:
    """Return the transition matrix and event summaries for a perspective."""
    transition_rows = db.execute(
        select(
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
            func.count(PerspectiveEvent.id),
        )
        .where(PerspectiveEvent.perspective_id == perspective_id)
        .group_by(PerspectiveEvent.old_tier, PerspectiveEvent.new_tier)
        .order_by(PerspectiveEvent.old_tier, PerspectiveEvent.new_tier)
    ).all()

    transitions: List[Dict[str, Any]] = [
        {
            "old_tier": old_tier,
            "new_tier": new_tier,
            "count": int(count),
        }
        for old_tier, new_tier, count in transition_rows
    ]

    total_events = int(
        db.scalar(
            select(func.count(PerspectiveEvent.id)).where(
                PerspectiveEvent.perspective_id == perspective_id
            )
        )
        or 0
    )

    unseen_events = int(
        db.scalar(
            select(func.count(PerspectiveEvent.id)).where(
                PerspectiveEvent.perspective_id == perspective_id,
                PerspectiveEvent.seen.is_(False),
            )
        )
        or 0
    )

    last_event = db.scalar(
        select(func.max(PerspectiveEvent.created_at)).where(
            PerspectiveEvent.perspective_id == perspective_id
        )
    )

    created_times = db.execute(
        select(PerspectiveEvent.created_at).where(
            PerspectiveEvent.perspective_id == perspective_id
        )
    ).scalars().all()

    average_hours_since_last_event: float | None = None
    if created_times:
        now = datetime.now(timezone.utc)
        ages: List[float] = []
        for created_at in created_times:
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            ages.append(max(0.0, (now - created_at).total_seconds() / 3600.0))
        average_hours_since_last_event = sum(ages) / len(ages)

    last_event_at = last_event.isoformat() if last_event is not None else None

    return {
        "perspective_id": perspective_id,
        "transitions": transitions,
        "total_events": total_events,
        "unseen_events": unseen_events,
        "last_event_at": last_event_at,
        "average_hours_since_last_event": average_hours_since_last_event,
    }


def get_transition_matrix(db: Session, perspective_id: str) -> Dict[str, Any]:
    """Compatibility entry point for the transition summary."""
    return get_transition_data(db, perspective_id)


def transition_matrix(db: Session, perspective_id: str) -> Dict[str, Any]:
    """Compatibility entry point for the transition summary."""
    return get_transition_data(db, perspective_id)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    id=1,
                    perspective_id="p1",
                    server_id="s1",
                    change_type="tier_change",
                    old_tier="free",
                    new_tier="pro",
                    seen=True,
                    created_at=datetime.now(timezone.utc),
                ),
                PerspectiveEvent(
                    id=2,
                    perspective_id="p1",
                    server_id="s2",
                    change_type="tier_change",
                    old_tier="free",
                    new_tier="pro",
                    seen=False,
                    created_at=datetime.now(timezone.utc),
                ),
                PerspectiveEvent(
                    id=3,
                    perspective_id="p1",
                    server_id="s3",
                    change_type="tier_change",
                    old_tier="pro",
                    new_tier="enterprise",
                    seen=True,
                    created_at=datetime.now(timezone.utc),
                ),
                PerspectiveEvent(
                    id=4,
                    perspective_id="p1",
                    server_id="s4",
                    change_type="tier_change",
                    old_tier="enterprise",
                    new_tier="pro",
                    seen=True,
                    created_at=datetime.now(timezone.utc),
                ),
                PerspectiveEvent(
                    id=5,
                    perspective_id="p2",
                    server_id="s5",
                    change_type="tier_change",
                    old_tier="free",
                    new_tier="pro",
                    seen=True,
                    created_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/perspectives/events/transitions")
    def read_transitions(
        perspective_id: str,
        db: Session = Depends(get_session),
    ):
        return get_transition_data(db, perspective_id)

    response = TestClient(test_app).get(
        "/api/perspectives/events/transitions",
        params={"perspective_id": "p1"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["perspective_id"] == "p1"
    assert payload["total_events"] == 4
    assert payload["unseen_events"] == 1
    assert all(
        transition["count"] > 0
        for transition in payload["transitions"]
    )
    assert sum(
        transition["count"] for transition in payload["transitions"]
    ) == 4
    print("PASS")
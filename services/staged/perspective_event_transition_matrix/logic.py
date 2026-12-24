"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def _tier_sort_key(value: Optional[str]) -> tuple[bool, str]:
    return (value is None, value or "")


def get_perspective_event_transition_matrix(db: Session) -> Dict[str, Any]:
    """Return per-perspective tier transitions and a global change-type count."""
    perspective_rows = db.execute(
        select(
            PerspectiveEvent.perspective_id,
            func.count(PerspectiveEvent.id).label("events"),
            func.count(func.distinct(PerspectiveEvent.server_id)).label("servers"),
            func.coalesce(
                func.sum(
                    case(
                        (PerspectiveEvent.seen.is_(False), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("unseen"),
        )
        .group_by(PerspectiveEvent.perspective_id)
        .order_by(PerspectiveEvent.perspective_id)
    ).all()

    transition_rows = db.execute(
        select(
            PerspectiveEvent.perspective_id,
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
            func.count(PerspectiveEvent.id).label("count"),
        )
        .group_by(
            PerspectiveEvent.perspective_id,
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
        )
    ).all()

    transitions_by_perspective: Dict[str, List[Dict[str, Any]]] = {}
    for perspective_id, old_tier, new_tier, count in transition_rows:
        key = str(perspective_id)
        transitions_by_perspective.setdefault(key, []).append(
            {
                "old_tier": old_tier,
                "new_tier": new_tier,
                "count": int(count),
            }
        )

    perspectives: List[Dict[str, Any]] = []
    for perspective_id, events, servers, unseen in perspective_rows:
        key = str(perspective_id)
        transitions = transitions_by_perspective.get(key, [])
        transitions.sort(
            key=lambda item: (
                _tier_sort_key(item["old_tier"]),
                _tier_sort_key(item["new_tier"]),
            )
        )
        perspectives.append(
            {
                "perspective_id": key,
                "events": int(events),
                "servers": int(servers),
                "unseen": int(unseen),
                "transitions": transitions,
            }
        )

    change_type_rows = db.execute(
        select(
            PerspectiveEvent.change_type,
            func.count(PerspectiveEvent.id).label("count"),
        )
        .group_by(PerspectiveEvent.change_type)
        .order_by(PerspectiveEvent.change_type)
    ).all()

    change_types = [
        {
            "change_type": str(change_type),
            "count": int(count),
        }
        for change_type, count in change_type_rows
    ]

    return {
        "perspectives": perspectives,
        "change_types": change_types,
        "total_events": sum(item["events"] for item in perspectives),
    }


def get_transition_matrix(db: Session) -> Dict[str, Any]:
    """Compatibility name for the perspective event transition computation."""
    return get_perspective_event_transition_matrix(db)


def get_event_transition_matrix(db: Session) -> Dict[str, Any]:
    """Compatibility name for the perspective event transition computation."""
    return get_perspective_event_transition_matrix(db)


def perspective_event_transition_matrix(db: Session) -> Dict[str, Any]:
    """Compatibility name for the perspective event transition computation."""
    return get_perspective_event_transition_matrix(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/perspectives/events/transitions")
    def read_transitions(db: Session = Depends(get_session)):
        return get_perspective_event_transition_matrix(db)

    with TestSession() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    perspective_id="perspective-a",
                    server_id="server-1",
                    change_type="upgrade",
                    old_tier="low",
                    new_tier="high",
                    seen=True,
                ),
                PerspectiveEvent(
                    perspective_id="perspective-a",
                    server_id="server-2",
                    change_type="downgrade",
                    old_tier="high",
                    new_tier="low",
                    seen=True,
                ),
                PerspectiveEvent(
                    perspective_id="perspective-b",
                    server_id="server-3",
                    change_type="update",
                    old_tier="medium",
                    new_tier="medium",
                    seen=False,
                ),
            ]
        )
        session.commit()

    response = TestClient(that_app).get("/api/perspectives/events/transitions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 3

    perspectives = {
        item["perspective_id"]: item for item in payload["perspectives"]
    }
    assert perspectives["perspective-a"]["events"] == 2
    assert perspectives["perspective-b"]["events"] == 1
    assert perspectives["perspective-b"]["unseen"] == 1

    upgrade_count = sum(
        transition["count"]
        for item in payload["perspectives"]
        for transition in item["transitions"]
        if transition["old_tier"] == "low"
        and transition["new_tier"] == "high"
    )
    assert upgrade_count == 1

    print("PASS")
"""logic.py -- perspective event tier transition computation layer."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def _normalised_tier(column):
    return case(
        (column.is_(None), "UNSET"),
        (column == "", "UNSET"),
        else_=column,
    )


def get_event_transition_matrix(
    db: Session,
    perspective_id: Optional[str] = None,
) -> Dict[str, object]:
    """Return tier transitions and change-type counts for perspective events."""
    old_tier = _normalised_tier(PerspectiveEvent.old_tier)
    new_tier = _normalised_tier(PerspectiveEvent.new_tier)

    transition_query = select(
        old_tier.label("old_tier"),
        new_tier.label("new_tier"),
        func.count().label("count"),
    )
    total_query = select(func.count()).select_from(PerspectiveEvent)
    change_type_query = select(
        PerspectiveEvent.change_type,
        func.count().label("count"),
    )

    if perspective_id is not None:
        transition_query = transition_query.where(
            PerspectiveEvent.perspective_id == perspective_id
        )
        total_query = total_query.where(
            PerspectiveEvent.perspective_id == perspective_id
        )
        change_type_query = change_type_query.where(
            PerspectiveEvent.perspective_id == perspective_id
        )

    transition_rows = db.execute(
        transition_query.group_by(old_tier, new_tier).order_by(old_tier, new_tier)
    ).all()
    total_events = int(db.execute(total_query).scalar_one())
    change_type_rows = db.execute(
        change_type_query.group_by(PerspectiveEvent.change_type).order_by(
            PerspectiveEvent.change_type
        )
    ).all()

    transitions: List[Dict[str, object]] = [
        {
            "old_tier": row.old_tier,
            "new_tier": row.new_tier,
            "count": int(row.count),
        }
        for row in transition_rows
    ]
    by_change_type: List[Dict[str, object]] = [
        {
            "change_type": row.change_type,
            "count": int(row.count),
        }
        for row in change_type_rows
    ]

    return {
        "total_events": total_events,
        "transitions": transitions,
        "by_change_type": by_change_type,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


get_transition_matrix = get_event_transition_matrix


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
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        test_db.add_all(
            [
                PerspectiveEvent(
                    id=1,
                    perspective_id="perspective-1",
                    server_id="server-1",
                    change_type="tier_change",
                    old_tier="HIGH",
                    new_tier="CRITICAL",
                ),
                PerspectiveEvent(
                    id=2,
                    perspective_id="perspective-1",
                    server_id="server-2",
                    change_type="tier_change",
                    old_tier="HIGH",
                    new_tier="CRITICAL",
                ),
                PerspectiveEvent(
                    id=3,
                    perspective_id="perspective-1",
                    server_id="server-3",
                    change_type="signal_change",
                    old_tier="",
                    new_tier="MEDIUM",
                ),
                PerspectiveEvent(
                    id=4,
                    perspective_id="perspective-1",
                    server_id="server-4",
                    change_type="signal_change",
                    old_tier="LOW",
                    new_tier="MEDIUM",
                ),
            ]
        )
        test_db.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/perspectives/event-transitions")
    def event_transitions(
        perspective_id: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return get_event_transition_matrix(db, perspective_id)

    with TestClient(test_app) as client:
        response = client.get(
            "/api/perspectives/event-transitions",
            params={"perspective_id": "perspective-1"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_events"] == 4
        assert {
            "old_tier": "HIGH",
            "new_tier": "CRITICAL",
            "count": 2,
        } in payload["transitions"]
        assert {
            "old_tier": "UNSET",
            "new_tier": "MEDIUM",
            "count": 1,
        } in payload["transitions"]
        assert {
            "change_type": "tier_change",
            "count": 2,
        } in payload["by_change_type"]
        assert {
            "change_type": "signal_change",
            "count": 2,
        } in payload["by_change_type"]

    print("PASS")
"""logic.py -- the service's data/computation layer for tier transitions.

Reads the authoritative PerspectiveEvent model through the application's
SQLAlchemy session and computes a transition matrix without maintaining any
secondary data store.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def perspective_tier_transition_matrix(
    db: Session,
    change_type: Optional[str] = "tier_change",
) -> Dict[str, object]:
    """Build a transition matrix for perspective tier-change events.

    ``change_type`` defaults to ``tier_change``.  Passing another value
    overrides that default and restricts the computation to that event type.
    """
    selected_change_type = "tier_change" if change_type is None else change_type

    total_events = int(
        db.execute(
            select(func.count(PerspectiveEvent.id)).where(
                PerspectiveEvent.change_type == selected_change_type
            )
        ).scalar_one()
    )

    rows = db.execute(
        select(
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
            func.count(PerspectiveEvent.id),
        )
        .where(PerspectiveEvent.change_type == selected_change_type)
        .group_by(PerspectiveEvent.old_tier, PerspectiveEvent.new_tier)
    ).all()

    matrix: List[Dict[str, object]] = [
        {
            "old_tier": old_tier,
            "new_tier": new_tier,
            "count": int(count),
        }
        for old_tier, new_tier, count in rows
    ]

    top_transitions = sorted(
        matrix,
        key=lambda transition: (
            -int(transition["count"]),
            str(transition["old_tier"]),
            str(transition["new_tier"]),
        ),
    )[:10]

    return {
        "total_events": total_events,
        "matrix": matrix,
        "top_transitions": top_transitions,
    }


# A short alias is useful to callers that refer to the computation by its
# operation rather than by the service name.
tier_transition_matrix = perspective_tier_transition_matrix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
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
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()

    @test_app.get("/api/perspectives/tier-transition-matrix")
    def tier_transition_matrix_endpoint(
        change_type: Optional[str] = Query(default=None),
        db: Session = Depends(get_session),
    ):
        return perspective_tier_transition_matrix(db, change_type)

    test_app.dependency_overrides[get_session] = override_get_session

    seed_session = TestSession()
    seed_session.add_all(
        [
            PerspectiveEvent(
                id=1,
                perspective_id=1,
                server_id=1,
                change_type="tier_change",
                old_tier="bronze",
                new_tier="silver",
            ),
            PerspectiveEvent(
                id=2,
                perspective_id=1,
                server_id=1,
                change_type="tier_change",
                old_tier="bronze",
                new_tier="silver",
            ),
            PerspectiveEvent(
                id=3,
                perspective_id=1,
                server_id=1,
                change_type="tier_change",
                old_tier="silver",
                new_tier="gold",
            ),
            PerspectiveEvent(
                id=4,
                perspective_id=1,
                server_id=1,
                change_type="tier_change",
                old_tier="silver",
                new_tier="gold",
            ),
            PerspectiveEvent(
                id=5,
                perspective_id=1,
                server_id=1,
                change_type="tier_change",
                old_tier="gold",
                new_tier="bronze",
            ),
            PerspectiveEvent(
                id=6,
                perspective_id=1,
                server_id=1,
                change_type="tier_change",
                old_tier="gold",
                new_tier="bronze",
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    response = TestClient(test_app).get(
        "/api/perspectives/tier-transition-matrix"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 6
    assert len(payload["matrix"]) == 3
    assert sum(item["count"] for item in payload["matrix"]) == 6
    assert [
        item["count"] for item in payload["top_transitions"]
    ] == sorted(
        (item["count"] for item in payload["top_transitions"]),
        reverse=True,
    )
    print("PASS")
"""Data and computation layer for the perspective change-type mix service."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def get_change_type_mix(db: Session) -> Dict[str, Any]:
    """Compute change-type counts, incomplete transitions, and top tier pairs."""
    change_type_rows = db.execute(
        select(PerspectiveEvent.change_type, func.count())
        .group_by(PerspectiveEvent.change_type)
        .order_by(func.count().desc(), PerspectiveEvent.change_type.asc())
    ).all()

    change_types = [
        {"change_type": str(change_type), "count": int(count)}
        for change_type, count in change_type_rows
    ]

    incomplete_transitions = int(
        db.execute(
            select(func.count())
            .select_from(PerspectiveEvent)
            .where(
                or_(
                    PerspectiveEvent.old_tier.is_(None),
                    PerspectiveEvent.new_tier.is_(None),
                )
            )
        ).scalar_one()
    )

    transition_rows = db.execute(
        select(
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
            func.count(),
        )
        .where(
            and_(
                PerspectiveEvent.old_tier.is_not(None),
                PerspectiveEvent.new_tier.is_not(None),
            )
        )
        .group_by(PerspectiveEvent.old_tier, PerspectiveEvent.new_tier)
        .order_by(
            func.count().desc(),
            PerspectiveEvent.old_tier.asc(),
            PerspectiveEvent.new_tier.asc(),
        )
        .limit(10)
    ).all()

    top_transitions = [
        {
            "old_tier": str(old_tier),
            "new_tier": str(new_tier),
            "count": int(count),
        }
        for old_tier, new_tier, count in transition_rows
    ]

    return {
        "total_events": sum(item["count"] for item in change_types),
        "change_types": change_types,
        "incomplete_transitions": incomplete_transitions,
        "top_transitions": top_transitions,
    }


change_type_mix = get_change_type_mix
compute_change_type_mix = get_change_type_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    perspective_id="perspective-1",
                    server_id="server-1",
                    change_type="added",
                    old_tier="low",
                    new_tier="medium",
                ),
                PerspectiveEvent(
                    perspective_id="perspective-1",
                    server_id="server-1",
                    change_type="added",
                    old_tier="low",
                    new_tier="medium",
                ),
                PerspectiveEvent(
                    perspective_id="perspective-1",
                    server_id="server-1",
                    change_type="added",
                    old_tier="low",
                    new_tier="medium",
                ),
                PerspectiveEvent(
                    perspective_id="perspective-1",
                    server_id="server-1",
                    change_type="modified",
                    old_tier="medium",
                    new_tier="high",
                ),
                PerspectiveEvent(
                    perspective_id="perspective-1",
                    server_id="server-1",
                    change_type="modified",
                    old_tier="high",
                    new_tier=None,
                ),
            ]
        )
        session.commit()

    class ChangeTypeCount(BaseModel):
        change_type: str
        count: int

    class TransitionCount(BaseModel):
        old_tier: str
        new_tier: str
        count: int

    class ChangeTypeMixResponse(BaseModel):
        total_events: int
        change_types: list[ChangeTypeCount]
        incomplete_transitions: int
        top_transitions: list[TransitionCount]

    that_app = FastAPI()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get(
        "/api/perspectives/change-type-mix",
        response_model=ChangeTypeMixResponse,
    )
    def change_type_mix_endpoint(db: Session = Depends(get_session)):
        return get_change_type_mix(db)

    response = TestClient(that_app).get("/api/perspectives/change-type-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 5
    assert payload["incomplete_transitions"] == 1
    assert max(item["count"] for item in payload["change_types"]) == 3
    print("PASS")
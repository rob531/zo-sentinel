from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent

from .logic import transition_matrix

router = APIRouter(prefix="/api", tags=["perspective-events"])


class TransitionCount(BaseModel):
    old_tier: str
    new_tier: str
    count: int


class TransitionResponse(BaseModel):
    perspective_id: str
    transitions: list[TransitionCount]
    total_events: int
    unseen_events: int
    last_event_at: str | None


def _last_event_at_as_string(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


@router.get(
    "/perspectives/events/transitions",
    response_model=TransitionResponse,
)
def get_transition_matrix(
    perspective_id: str = Query(..., min_length=1),
    db: Session = Depends(get_session),
) -> TransitionResponse:
    result = transition_matrix(db, perspective_id)
    return TransitionResponse(
        perspective_id=result["perspective_id"],
        transitions=[
            TransitionCount(
                old_tier=item["old_tier"],
                new_tier=item["new_tier"],
                count=item["count"],
            )
            for item in result["transitions"]
        ],
        total_events=result["total_events"],
        unseen_events=result["unseen_events"],
        last_event_at=_last_event_at_as_string(result.get("last_event_at")),
    )


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as test_db:
        now = datetime.now(timezone.utc)
        test_db.add_all(
            [
                PerspectiveEvent(
                    id=1,
                    perspective_id="p1",
                    server_id="s1",
                    change_type="tier_change",
                    old_tier="low",
                    new_tier="medium",
                    seen=True,
                    created_at=now - timedelta(hours=4),
                ),
                PerspectiveEvent(
                    id=2,
                    perspective_id="p1",
                    server_id="s2",
                    change_type="tier_change",
                    old_tier="low",
                    new_tier="medium",
                    seen=False,
                    created_at=now - timedelta(hours=3),
                ),
                PerspectiveEvent(
                    id=3,
                    perspective_id="p1",
                    server_id="s3",
                    change_type="tier_change",
                    old_tier="medium",
                    new_tier="high",
                    seen=True,
                    created_at=now - timedelta(hours=2),
                ),
                PerspectiveEvent(
                    id=4,
                    perspective_id="p1",
                    server_id="s4",
                    change_type="tier_change",
                    old_tier="medium",
                    new_tier="high",
                    seen=True,
                    created_at=now - timedelta(hours=1),
                ),
                PerspectiveEvent(
                    id=5,
                    perspective_id="p2",
                    server_id="s5",
                    change_type="tier_change",
                    old_tier="high",
                    new_tier="low",
                    seen=True,
                    created_at=now,
                ),
            ]
        )
        test_db.commit()

        def override_get_session():
            yield test_db

        that_app = FastAPI()
        that_app.dependency_overrides[get_session] = override_get_session
        that_app.include_router(router)

        response = TestClient(that_app).get(
            "/api/perspectives/events/transitions",
            params={"perspective_id": "p1"},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["perspective_id"] == "p1"
        assert payload["total_events"] == 4
        assert payload["unseen_events"] == 1
        assert all(
            item["count"] > 0
            for item in payload["transitions"]
        )
        assert {
            (item["old_tier"], item["new_tier"], item["count"])
            for item in payload["transitions"]
        } == {
            ("low", "medium", 2),
            ("medium", "high", 2),
        }

    print("PASS")
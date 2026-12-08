"""HTTP surface for the perspective event-type mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import event_type_mix as _event_type_mix
except ImportError:  # pragma: no cover - compatibility with older logic modules
    from .logic import get_event_type_mix as _event_type_mix


router = APIRouter(prefix="/api/perspective", tags=["perspective"])


class ChangeTypeCount(BaseModel):
    change_type: str
    count: int


class TierMoves(BaseModel):
    upgrades: int
    downgrades: int
    unchanged: int


class EventTypeMixResponse(BaseModel):
    total_events: int
    by_change_type: list[ChangeTypeCount]
    tier_moves: TierMoves
    unseen_backlog: int


@router.get("/event-type-mix", response_model=EventTypeMixResponse)
def get_event_type_mix(
    db: Session = Depends(get_session),
    days: int | None = Query(default=None, ge=1),
) -> EventTypeMixResponse:
    result = _event_type_mix(db, days=days)
    return EventTypeMixResponse.model_validate(result)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import PerspectiveEvent

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(engine, checkfirst=True)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    perspective_id="perspective-test",
                    server_id="server-1",
                    change_type="score_changed",
                    old_tier="low",
                    new_tier="high",
                    seen=False,
                    created_at=datetime.now(timezone.utc),
                ),
                PerspectiveEvent(
                    perspective_id="perspective-test",
                    server_id="server-2",
                    change_type="score_changed",
                    old_tier="high",
                    new_tier="low",
                    seen=True,
                    created_at=datetime.now(timezone.utc),
                ),
                PerspectiveEvent(
                    perspective_id="perspective-test",
                    server_id="server-3",
                    change_type="server_added",
                    old_tier="medium",
                    new_tier="medium",
                    seen=False,
                    created_at=datetime.now(timezone.utc),
                ),
                PerspectiveEvent(
                    perspective_id="perspective-test",
                    server_id="server-4",
                    change_type="server_added",
                    old_tier="medium",
                    new_tier="medium",
                    seen=True,
                    created_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/perspective/event-type-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 4
    assert len(payload["by_change_type"]) == 2
    assert payload["tier_moves"]["upgrades"] == 1
    assert payload["tier_moves"]["downgrades"] == 1
    print("PASS")
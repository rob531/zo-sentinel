from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import perspective_event_change_distribution

router = APIRouter(prefix="/api", tags=["perspective-event-distribution"])


class ChangeTypeCount(BaseModel):
    change_type: str
    count: int


class TierTransition(BaseModel):
    old_tier: str | None
    new_tier: str | None
    count: int


class PerspectiveEventCount(BaseModel):
    perspective_id: int
    events: int
    unseen_events: int
    last_event_at: datetime | None


class PerspectiveEventDistributionResponse(BaseModel):
    total_events: int
    by_change_type: list[ChangeTypeCount]
    tier_transitions: list[TierTransition]
    by_perspective: list[PerspectiveEventCount]
    unseen_events: int
    snapshot_count: int
    snapshots_last_24h: int


@router.get(
    "/perspective-event-distribution",
    response_model=PerspectiveEventDistributionResponse,
)
def get_perspective_event_distribution(
    db: Session = Depends(get_session),
) -> PerspectiveEventDistributionResponse:
    payload = perspective_event_change_distribution(db)
    return PerspectiveEventDistributionResponse.model_validate(payload)


if __name__ == "__main__":
    from datetime import timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base
    from app.models import PerspectiveEvent, PerspectiveSnapshot

    test_app = FastAPI()
    test_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        test_engine,
        tables=[PerspectiveEvent.__table__, PerspectiveSnapshot.__table__],
    )
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    perspective_id=1,
                    server_id=1,
                    change_type="tier_change",
                    old_tier="TRUSTED_GENERAL",
                    new_tier="CAUTION_LIMITED",
                    seen=True,
                    created_at=now,
                ),
                PerspectiveEvent(
                    perspective_id=1,
                    server_id=2,
                    change_type="tier_change",
                    old_tier=None,
                    new_tier="CAUTION_LIMITED",
                    seen=True,
                    created_at=now,
                ),
                PerspectiveEvent(
                    perspective_id=2,
                    server_id=3,
                    change_type="added",
                    old_tier=None,
                    new_tier=None,
                    seen=False,
                    created_at=now,
                ),
                PerspectiveEvent(
                    perspective_id=2,
                    server_id=4,
                    change_type="removed",
                    old_tier=None,
                    new_tier=None,
                    seen=True,
                    created_at=now,
                ),
                PerspectiveSnapshot(
                    perspective_id=1,
                    membership={},
                    taken_at=now,
                ),
                PerspectiveSnapshot(
                    perspective_id=2,
                    membership={},
                    taken_at=now - timedelta(days=2),
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/perspective-event-distribution")
    response.raise_for_status()
    data = response.json()
    assert data["total_events"] == 4
    assert data["unseen_events"] == 1
    assert {
        "old_tier": "TRUSTED_GENERAL",
        "new_tier": "CAUTION_LIMITED",
        "count": 1,
    } in data["tier_transitions"]
    assert data["snapshot_count"] == 2
    print("PASS")
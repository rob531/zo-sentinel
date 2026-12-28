"""logic.py -- the service's data/computation layer for created-hourly events."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import PerspectiveEvent


class CreatedHourlyPoint(BaseModel):
    hour: datetime
    count: int


class CreatedHourlyResponse(BaseModel):
    days: int
    series: List[CreatedHourlyPoint]
    total: int


def _utc_hour(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise TypeError("hour bucket is not a datetime")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.replace(minute=0, second=0, microsecond=0, tzinfo=timezone.utc)


def _python_buckets(
    db: Session, cutoff: datetime
) -> Dict[datetime, int]:
    created_at_values = db.execute(
        select(PerspectiveEvent.created_at).where(
            PerspectiveEvent.created_at >= cutoff
        )
    ).scalars()
    buckets: Dict[datetime, int] = {}
    for created_at in created_at_values:
        hour = _utc_hour(created_at)
        buckets[hour] = buckets.get(hour, 0) + 1
    return buckets


def get_created_hourly(db: Session, days: int = 7) -> Dict[str, Any]:
    """Return perspective event counts grouped by UTC hour over ``days`` days."""
    if days < 0:
        raise ValueError("days must be non-negative")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(days=days)
    hour_expression = func.date_trunc("hour", PerspectiveEvent.created_at)

    try:
        rows = db.execute(
            select(hour_expression.label("hour"), func.count(PerspectiveEvent.id))
            .where(PerspectiveEvent.created_at >= cutoff)
            .group_by(hour_expression)
            .order_by(hour_expression)
        ).all()
        buckets = {
            _utc_hour(hour): int(count)
            for hour, count in rows
        }
    except SQLAlchemyError:
        # SQLite and other databases without date_trunc use UTC bucketing in Python.
        db.rollback()
        buckets = _python_buckets(db, cutoff)

    series = [
        {"hour": hour, "count": count}
        for hour, count in sorted(buckets.items())
    ]
    return {
        "days": days,
        "series": series,
        "total": sum(point["count"] for point in series),
    }


def created_hourly(db: Session, days: int = 7) -> Dict[str, Any]:
    """Compatibility name for callers using the endpoint-oriented name."""
    return get_created_hourly(db, days)


def perspective_event_created_hourly(
    db: Session, days: int = 7
) -> Dict[str, Any]:
    """Return the created-hourly perspective event result."""
    return get_created_hourly(db, days)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(engine, checkfirst=True)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session() -> Iterable[Session]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get(
        "/api/perspectives/events/created-hourly",
        response_model=CreatedHourlyResponse,
    )
    def endpoint(days: int = 7, db: Session = Depends(get_session)):
        return get_created_hourly(db, days)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    first_hour = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    second_hour = first_hour - timedelta(hours=2)

    with TestingSession() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    perspective_id=1,
                    server_id=1,
                    change_type="created",
                    created_at=first_hour,
                ),
                PerspectiveEvent(
                    perspective_id=1,
                    server_id=1,
                    change_type="created",
                    created_at=first_hour,
                ),
                PerspectiveEvent(
                    perspective_id=1,
                    server_id=1,
                    change_type="created",
                    created_at=second_hour,
                ),
            ]
        )
        session.commit()

    with TestClient(local_app) as client:
        response = client.get(
            "/api/perspectives/events/created-hourly",
            params={"days": 7},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert len(payload["series"]) == 2
        assert sorted(point["count"] for point in payload["series"]) == [1, 2]

    print("PASS")


if __name__ == "__main__":
    _self_test()
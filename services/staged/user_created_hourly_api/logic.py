"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real users table through the app SQLAlchemy session and computes
UTC hourly user-creation counts for the requested rolling window.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User


def _utc(value: datetime) -> datetime:
    """Interpret naive database timestamps as UTC and normalize aware ones."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _hour_label(value: datetime) -> str:
    """Return a stable UTC ISO-8601 hour label."""
    return _utc(value).strftime("%Y-%m-%dT%H:00:00Z")


def _window_bounds(days: int) -> tuple[datetime, datetime]:
    """Build bounds suitable for the configured DateTime column."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    upper = now

    if getattr(User.created_at.type, "timezone", False):
        return cutoff, upper
    return cutoff.replace(tzinfo=None), upper.replace(tzinfo=None)


def created_hourly(
    db: Session = Depends(get_session), days: int = 30
) -> Dict[str, Any]:
    """Count users created in each UTC hour during the last ``days`` days."""
    days = max(1, min(int(days), 3650))
    cutoff, upper = _window_bounds(days)

    try:
        rows = db.execute(
            select(
                func.date_trunc("hour", User.created_at),
                func.count(User.id),
            )
            .where(User.created_at >= cutoff, User.created_at <= upper)
            .group_by(func.date_trunc("hour", User.created_at))
            .order_by(func.date_trunc("hour", User.created_at))
        ).all()
        buckets = {
            _hour_label(bucket): int(count)
            for bucket, count in rows
            if bucket is not None
        }
    except SQLAlchemyError:
        # SQLite and other stores without date_trunc use the same real ORM
        # session with pure-Python UTC bucketing.
        db.rollback()
        rows = db.execute(
            select(User.created_at).where(
                User.created_at >= cutoff,
                User.created_at <= upper,
            )
        ).all()
        buckets = {}
        for (created_at,) in rows:
            if created_at is None:
                continue
            bucket = _utc(created_at).replace(
                minute=0, second=0, microsecond=0
            )
            label = _hour_label(bucket)
            buckets[label] = buckets.get(label, 0) + 1

    series: List[Dict[str, Any]] = [
        {"hour": hour, "count": buckets[hour]} for hour in sorted(buckets)
    ]
    return {
        "days": days,
        "series": series,
        "total": sum(item["count"] for item in series),
    }


# Keep the service-specific name available to the thin router as well.
user_created_hourly = created_hourly
get_created_hourly = created_hourly


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Org

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(test_engine)
    User.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    first_bucket = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    second_bucket = first_bucket - timedelta(hours=1)

    with TestSession() as session:
        session.add(Org(id=1, name="Test Org"))
        session.add_all(
            [
                User(
                    id=1,
                    email="one@example.test",
                    password_hash="hash-1",
                    org_id=1,
                    created_at=first_bucket,
                ),
                User(
                    id=2,
                    email="two@example.test",
                    password_hash="hash-2",
                    org_id=1,
                    created_at=first_bucket,
                ),
                User(
                    id=3,
                    email="three@example.test",
                    password_hash="hash-3",
                    org_id=1,
                    created_at=second_bucket,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/users/created-hourly")
    def _created_hourly_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return created_hourly(db=db, days=days)

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session
    with TestClient(that_app) as client:
        response = client.get("/api/users/created-hourly?days=30")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert len(payload["series"]) == 2
        assert sorted(item["count"] for item in payload["series"]) == [1, 2]
        assert any(
            item["hour"] == _hour_label(first_bucket) and item["count"] == 2
            for item in payload["series"]
        )

    print("PASS")
"""Data and computation for observed handshake age buckets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


AGE_BUCKETS = ("0-1d", "1-7d", "7-30d", "30-90d", "90d+")


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def calculate_age_bucket(
    observed_at: datetime, now: datetime | None = None
) -> str:
    """Return the configured bucket for an observation age."""
    current = now or _utc_now_naive()
    current = _as_naive_utc(current)
    age = current - _as_naive_utc(observed_at)

    if age <= timedelta(days=1):
        return "0-1d"
    if age <= timedelta(days=7):
        return "1-7d"
    if age <= timedelta(days=30):
        return "7-30d"
    if age <= timedelta(days=90):
        return "30-90d"
    return "90d+"


def get_age_bucket_counts(db: Session) -> Dict[str, int]:
    """Count handshake readings by their age relative to the current time."""
    observed_times = db.execute(
        select(McpHandshakeReading.observed_at)
    ).scalars().all()
    counts = {bucket: 0 for bucket in AGE_BUCKETS}
    now = _utc_now_naive()

    for observed_at in observed_times:
        counts[calculate_age_bucket(observed_at, now)] += 1

    return counts


def count_total_readings(db: Session) -> int:
    """Count all handshake readings."""
    return int(
        db.execute(
            select(func.count(McpHandshakeReading.id))
        ).scalar_one()
    )


def count_servers_with_init_failure(db: Session) -> int:
    """Count distinct servers whose latest-style init status is not 200."""
    return int(
        db.execute(
            select(func.count(func.distinct(McpHandshakeReading.server_id))).where(
                McpHandshakeReading.init_status != 200
            )
        ).scalar_one()
    )


def get_observed_age_buckets(db: Session) -> Dict[str, Any]:
    """Build the complete observed-age-buckets response payload."""
    counts = get_age_bucket_counts(db)
    return {
        "total_readings": count_total_readings(db),
        "buckets": [
            {"bucket": bucket, "count": counts[bucket]}
            for bucket in AGE_BUCKETS
        ],
        "servers_with_init_failure": count_servers_with_init_failure(db),
    }


def get_handshake_observed_age_buckets(db: Session) -> Dict[str, Any]:
    return get_observed_age_buckets(db)


def observed_age_buckets(db: Session) -> Dict[str, Any]:
    return get_observed_age_buckets(db)


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    now = _utc_now_naive()
    test_app = FastAPI()

    @test_app.get("/api/handshakes/observed-age-buckets")
    def observed_age_buckets_endpoint(db: Session = Depends(get_session)):
        return get_observed_age_buckets(db)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with session_factory() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-recent",
                    read_date=now.isoformat(),
                    init_status=200,
                    observed_at=now - timedelta(hours=5),
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-two-days",
                    read_date=now.isoformat(),
                    init_status=200,
                    observed_at=now - timedelta(days=2),
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-failed-init",
                    read_date=now.isoformat(),
                    init_status=500,
                    observed_at=now - timedelta(days=15),
                ),
                McpHandshakeReading(
                    id=4,
                    server_id="server-old",
                    read_date=now.isoformat(),
                    init_status=200,
                    observed_at=now - timedelta(days=120),
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/handshakes/observed-age-buckets")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_readings"] == 4
        buckets = {item["bucket"]: item["count"] for item in payload["buckets"]}
        assert buckets["90d+"] == 1
        assert payload["servers_with_init_failure"] == 1

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()
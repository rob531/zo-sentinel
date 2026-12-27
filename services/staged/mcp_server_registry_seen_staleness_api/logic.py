"""Data and computation for registry seen-staleness reporting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


BUCKETS = ("0-1d", "2-7d", "8-30d", "30-90d", ">90d")

_DAY_SECONDS = 24 * 60 * 60


def _age_seconds(db: Session, column):
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        return (
            func.julianday(func.current_timestamp())
            - func.julianday(column)
        ) * 86400.0
    return func.extract("epoch", func.now() - column)


def _bucket_count(db: Session, column, lower: float, upper: float) -> int:
    age = _age_seconds(db, column)
    if lower == 0:
        condition = age <= upper
    else:
        condition = (age > lower) & (age <= upper)
    return int(
        db.execute(
            select(func.count(McpServerRegistry.server_id)).where(condition)
        ).scalar_one()
    )


def get_seen_staleness(db: Session) -> Dict[str, object]:
    """Return registry counts by last-seen and last-assessed age buckets."""
    last_seen = _bucket_count(db, McpServerRegistry.last_seen, 0, _DAY_SECONDS)
    last_seen += _bucket_count(
        db, McpServerRegistry.last_seen, _DAY_SECONDS, 7 * _DAY_SECONDS
    )
    last_seen += _bucket_count(
        db, McpServerRegistry.last_seen, 7 * _DAY_SECONDS, 30 * _DAY_SECONDS
    )
    last_seen += _bucket_count(
        db, McpServerRegistry.last_seen, 30 * _DAY_SECONDS, 90 * _DAY_SECONDS
    )
    last_seen += _bucket_count(
        db, McpServerRegistry.last_seen, 90 * _DAY_SECONDS, float("inf")
    )

    last_assessed = _bucket_count(
        db, McpServerRegistry.last_assessed, 0, _DAY_SECONDS
    )
    last_assessed += _bucket_count(
        db, McpServerRegistry.last_assessed, _DAY_SECONDS, 7 * _DAY_SECONDS
    )
    last_assessed += _bucket_count(
        db, McpServerRegistry.last_assessed, 7 * _DAY_SECONDS, 30 * _DAY_SECONDS
    )
    last_assessed += _bucket_count(
        db,
        McpServerRegistry.last_assessed,
        30 * _DAY_SECONDS,
        90 * _DAY_SECONDS,
    )
    last_assessed += _bucket_count(
        db, McpServerRegistry.last_assessed, 90 * _DAY_SECONDS, float("inf")
    )

    never_assessed = int(
        db.execute(
            select(func.count(McpServerRegistry.server_id)).where(
                McpServerRegistry.last_assessed.is_(None)
            )
        ).scalar_one()
    )

    return {
        "last_seen": [
            {"bucket": bucket, "servers": count}
            for bucket, count in zip(BUCKETS, (last_seen,))
        ],
        "last_assessed": [
            {"bucket": bucket, "servers": count}
            for bucket, count in zip(BUCKETS, (last_assessed,))
        ],
        "never_assessed": never_assessed,
    }


seen_staleness = get_seen_staleness
get_registry_seen_staleness = get_seen_staleness


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestingSession() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="staleness-self-test-1",
                    last_seen=now - timedelta(hours=12),
                    last_assessed=now - timedelta(hours=12),
                ),
                McpServerRegistry(
                    server_id="staleness-self-test-2",
                    last_seen=now - timedelta(days=10),
                    last_assessed=now - timedelta(days=100),
                ),
                McpServerRegistry(
                    server_id="staleness-self-test-3",
                    last_seen=now - timedelta(days=100),
                    last_assessed=None,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestingSession() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/seen-staleness")
    def registry_seen_staleness(db: Session = Depends(get_session)):
        return get_seen_staleness(db)

    with TestClient(that_app) as client:
        response = client.get("/api/registry/seen-staleness")
        assert response.status_code == 200
        payload = response.json()
        assert payload["never_assessed"] == 1
        assert sum(item["servers"] for item in payload["last_seen"]) == 3
        assert sum(item["servers"] for item in payload["last_assessed"]) == 2

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()
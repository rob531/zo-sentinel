"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BUCKETS = ("lt_7d", "7_30d", "30_90d", "gt_90d", "never_seen")


def _python_bucket(last_seen: datetime | None) -> str:
    """Return the bucket for a timestamp when the session is SQLite."""
    if last_seen is None:
        return "never_seen"

    now = datetime.now(timezone.utc)
    if last_seen.tzinfo is None:
        now = now.replace(tzinfo=None)
        age_days = (now - last_seen).total_seconds() / 86400.0
    else:
        age_days = (now - last_seen).total_seconds() / 86400.0

    if age_days < 7:
        return "lt_7d"
    if age_days < 30:
        return "7_30d"
    if age_days < 90:
        return "30_90d"
    return "gt_90d"


def get_age_buckets(db: Session) -> Dict[str, int]:
    """Count registry servers by age derived from last_seen."""
    age_days = (
        func.extract("epoch", func.now() - McpServerRegistry.last_seen) / 86400
    )
    bucket_expression = case(
        (McpServerRegistry.last_seen.is_(None), "never_seen"),
        (age_days < 7, "lt_7d"),
        (age_days < 30, "7_30d"),
        (age_days < 90, "30_90d"),
        else_="gt_90d",
    )

    try:
        dialect = db.get_bind().dialect.name
    except Exception:
        dialect = ""

    if dialect == "sqlite":
        rows = db.execute(select(McpServerRegistry.last_seen)).all()
        counts = {bucket: 0 for bucket in BUCKETS}
        for (last_seen,) in rows:
            counts[_python_bucket(last_seen)] += 1
        return counts

    rows = db.execute(
        select(bucket_expression.label("bucket"), func.count().label("server_count"))
        .group_by(bucket_expression)
    ).all()

    counts = {bucket: 0 for bucket in BUCKETS}
    for bucket, count in rows:
        if bucket in counts:
            counts[bucket] = int(count)
    return counts


def age_bucket_counts(db: Session) -> Dict[str, int]:
    """Compatibility alias for callers using the service's count name."""
    return get_age_buckets(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    class AgeBucket(BaseModel):
        bucket: str
        servers: int

    class AgeBucketResponse(BaseModel):
        total: int
        buckets: list[AgeBucket]

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = testing_session()
        try:
            yield session
        finally:
            session.close()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session = testing_session()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="age-2-days",
                    last_seen=now.replace(microsecond=0) - __import__("datetime").timedelta(days=2),
                ),
                McpServerRegistry(
                    server_id="age-40-days",
                    last_seen=now.replace(microsecond=0) - __import__("datetime").timedelta(days=40),
                ),
                McpServerRegistry(
                    server_id="age-200-days",
                    last_seen=now.replace(microsecond=0) - __import__("datetime").timedelta(days=200),
                ),
                McpServerRegistry(server_id="age-never-seen", last_seen=None),
            ]
        )
        session.commit()
    finally:
        session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/age-buckets", response_model=AgeBucketResponse)
    def registry_age_buckets(db: Session = Depends(get_session)):
        counts = get_age_buckets(db)
        return {
            "total": sum(counts.values()),
            "buckets": [
                {"bucket": bucket, "servers": counts[bucket]} for bucket in BUCKETS
            ],
        }

    response = TestClient(that_app).get("/api/registry/age-buckets")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["buckets"]) == 5
    assert next(item["servers"] for item in payload["buckets"] if item["bucket"] == "lt_7d") == 1
    assert next(item["servers"] for item in payload["buckets"] if item["bucket"] == "never_seen") == 1
    assert payload["total"] == 4
    print("PASS")
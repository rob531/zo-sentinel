"""Logic for the registry verdict-assignment lag service."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from statistics import median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return None


def _lag_hours(row: Any, lag_value: Any = None) -> float | None:
    if lag_value is not None:
        return float(lag_value)

    first_seen = _as_datetime(row.first_seen)
    last_assessed = _as_datetime(row.last_assessed)
    if first_seen is None or last_assessed is None:
        return None
    return (last_assessed - first_seen).total_seconds() / 3600.0


def registry_verdict_lag(db: Session, bucket_hours: int) -> dict[str, Any]:
    """Compute verdict-assignment lag buckets and per-source medians."""
    if bucket_hours <= 0:
        raise ValueError("bucket_hours must be positive")

    bind = db.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    fields = (
        McpServerRegistry.server_id,
        McpServerRegistry.first_seen,
        McpServerRegistry.last_assessed,
        McpServerRegistry.verdict,
        McpServerRegistry.registry_source,
    )

    if is_postgres:
        lag_expression = (
            func.extract(
                "epoch",
                McpServerRegistry.last_assessed - McpServerRegistry.first_seen,
            )
            / 3600.0
        )
        statement = select(*fields, lag_expression.label("lag_hours"))
    else:
        statement = select(*fields)

    rows = db.execute(statement).all()
    bucket_counts: dict[tuple[int, int], int] = defaultdict(int)
    source_lags: dict[str, list[float]] = defaultdict(list)
    never_assessed = 0

    for row in rows:
        if row.verdict is None:
            never_assessed += 1
            continue

        lag = _lag_hours(row, getattr(row, "lag_hours", None))
        if lag is None:
            continue

        lower = int(math.floor(lag / bucket_hours)) * bucket_hours
        upper = lower + bucket_hours
        bucket_counts[(lower, upper)] += 1

        source = row.registry_source or "unknown"
        source_lags[source].append(lag)

    buckets = [
        {
            "lower_hours": lower,
            "upper_hours": upper,
            "count": count,
        }
        for (lower, upper), count in sorted(bucket_counts.items())
    ]
    by_source = [
        {
            "registry_source": source,
            "count": len(values),
            "median_lag_hours": float(median(values)),
        }
        for source, values in sorted(source_lags.items())
    ]

    return {
        "bucket_hours": bucket_hours,
        "buckets": buckets,
        "by_source": by_source,
        "never_assessed": never_assessed,
        "total": len(rows),
    }


def verdict_lag_distribution(db: Session, bucket_hours: int) -> dict[str, Any]:
    """Compatibility name for the registry verdict-lag computation."""
    return registry_verdict_lag(db, bucket_hours)


def get_verdict_lag_distribution(
    db: Session, bucket_hours: int
) -> dict[str, Any]:
    """Compatibility name for the registry verdict-lag computation."""
    return registry_verdict_lag(db, bucket_hours)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    first_seen = datetime(2025, 1, 1, 0, 0, 0)
    seeded = [
        McpServerRegistry(
            server_id="self-test-1",
            first_seen=first_seen,
            last_assessed=first_seen + timedelta(hours=2),
            verdict="safe",
            registry_source="alpha",
        ),
        McpServerRegistry(
            server_id="self-test-2",
            first_seen=first_seen,
            last_assessed=first_seen + timedelta(hours=10),
            verdict="safe",
            registry_source="alpha",
        ),
        McpServerRegistry(
            server_id="self-test-3",
            first_seen=first_seen,
            last_assessed=first_seen + timedelta(hours=25),
            verdict="risky",
            registry_source="beta",
        ),
        McpServerRegistry(
            server_id="self-test-4",
            first_seen=first_seen,
            last_assessed=first_seen + timedelta(hours=49),
            verdict="risky",
            registry_source="beta",
        ),
        McpServerRegistry(
            server_id="self-test-5",
            first_seen=first_seen,
            last_assessed=None,
            verdict=None,
            registry_source="beta",
        ),
    ]

    with SessionLocal() as session:
        session.add_all(seeded)
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/verdict-lag")
    def verdict_lag_endpoint(bucket_hours: int = 24):
        with SessionLocal() as session:
            return registry_verdict_lag(session, bucket_hours)

    with TestClient(that_app) as client:
        response = client.get(
            "/api/registry/verdict-lag", params={"bucket_hours": 24}
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 5
        assert payload["never_assessed"] == 1
        assert any(bucket["count"] > 0 for bucket in payload["buckets"])

    print("PASS")
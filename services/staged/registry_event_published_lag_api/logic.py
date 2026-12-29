from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _percentile(values: List[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def _median(values: List[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return float((ordered[middle - 1] + ordered[middle]) / 2.0)


def published_lag_metrics(db: Session) -> Dict[str, Any]:
    """Return per-registry published-event ingestion lag statistics."""
    rows = db.execute(
        select(
            McpRegistryEvent.registry_name,
            McpRegistryEvent.version,
            McpRegistryEvent.server_id,
            McpRegistryEvent.published_at,
            McpRegistryEvent.remote_host,
            McpRegistryEvent.registry_type,
            McpRegistryEvent.ecosystem,
            McpRegistryEvent.package,
            McpRegistryEvent.observed_at,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        registry_name = row.registry_name or "unknown"
        registry = grouped.setdefault(
            registry_name,
            {
                "registry_name": registry_name,
                "event_count": 0,
                "servers": set(),
                "lags": [],
                "negative_lag_count": 0,
            },
        )
        registry["event_count"] += 1
        if row.server_id is not None:
            registry["servers"].add(row.server_id)

        if row.published_at is None or row.observed_at is None:
            continue

        lag_hours = (
            _as_utc(row.observed_at) - _as_utc(row.published_at)
        ).total_seconds() / 3600.0
        registry["lags"].append(lag_hours)
        if lag_hours < 0:
            registry["negative_lag_count"] += 1

    registries: List[Dict[str, Any]] = []
    for registry_name in sorted(grouped):
        registry = grouped[registry_name]
        lags = registry["lags"]
        registries.append(
            {
                "registry_name": registry_name,
                "event_count": int(registry["event_count"]),
                "distinct_servers": int(len(registry["servers"])),
                "median_lag_hours": _median(lags),
                "p90_lag_hours": _percentile(lags, 0.90),
                "negative_lag_count": int(registry["negative_lag_count"]),
            }
        )

    worst_registry: Optional[Dict[str, Any]] = None
    if registries:
        worst_registry = max(
            registries,
            key=lambda item: (
                item["p90_lag_hours"],
                item["negative_lag_count"],
                item["event_count"],
                item["registry_name"],
            ),
        )

    return {
        "registries": registries,
        "worst_registry": worst_registry,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


registry_event_published_lag = published_lag_metrics
get_published_lag_report = published_lag_metrics
compute_published_lag = published_lag_metrics


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine)

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/events/published-lag")
    def published_lag_endpoint(db: Session = Depends(get_session)):
        return published_lag_metrics(db)

    with TestingSession() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    registry_name="registry-a",
                    version="1.0.0",
                    published_at=datetime(2024, 1, 1, 0, 0, 0),
                    observed_at=datetime(2024, 1, 1, 1, 0, 0),
                ),
                McpRegistryEvent(
                    registry_name="registry-a",
                    version="1.0.1",
                    published_at=datetime(2024, 1, 1, 1, 0, 0),
                    observed_at=datetime(2024, 1, 1, 3, 0, 0),
                ),
                McpRegistryEvent(
                    registry_name="registry-a",
                    version="1.0.2",
                    published_at=datetime(2024, 1, 1, 2, 0, 0),
                    observed_at=datetime(2024, 1, 1, 5, 0, 0),
                ),
                McpRegistryEvent(
                    registry_name="registry-b",
                    version="2.0.0",
                    published_at=datetime(2024, 1, 1, 0, 0, 0),
                    observed_at=datetime(2024, 1, 1, 4, 0, 0),
                ),
                McpRegistryEvent(
                    registry_name="registry-b",
                    version="2.0.1",
                    published_at=datetime(2024, 1, 1, 0, 0, 0),
                    observed_at=datetime(2024, 1, 1, 6, 0, 0),
                ),
            ]
        )
        session.commit()

    client = TestClient(test_app)
    response = client.get("/api/registry/events/published-lag")
    assert response.status_code == 200
    payload = response.json()
    names = {item["registry_name"] for item in payload["registries"]}
    assert "registry-a" in names
    assert "registry-b" in names
    first = next(item for item in payload["registries"] if item["registry_name"] == "registry-a")
    assert first["event_count"] == 3
    assert isinstance(first["median_lag_hours"], float)
    assert first["median_lag_hours"] >= 0
    print("PASS")
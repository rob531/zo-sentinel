"""logic.py -- the service's data/computation layer (one concern, one file).

Queries the latest health row for each service and computes a read-only
roster with fresh, aging, and stale buckets.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import MetaData, Table, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _health_table(db: Session) -> Table:
    metadata = MetaData(
        naming_convention=McpServerRegistry.metadata.naming_convention
    )
    return Table(
        "service_health",
        metadata,
        autoload_with=db.get_bind(),
    )


def decode_meta(value: Any) -> Any:
    """Decode a JSON metadata value without allowing malformed data to fail."""
    if value is None or isinstance(value, (dict, list, int, float, bool)):
        return value
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, (bytes, bytearray)):
        try:
            value = bytes(value).decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return value


def _as_utc(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        seconds = float(value)
        if abs(seconds) > 100_000_000_000:
            seconds /= 1000.0
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        candidate = value.strip()
        if candidate.endswith("Z"):
            candidate = candidate[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def _bucket(age_seconds: int) -> str:
    if age_seconds <= 300:
        return "fresh"
    if age_seconds <= 3600:
        return "aging"
    return "stale"


def build_health_roster(db: Session) -> Dict[str, Any]:
    """Return the latest health row per service with age-based buckets."""
    health = _health_table(db)
    latest_order = [
        health.c.last_heartbeat.is_(None),
        health.c.last_heartbeat.desc(),
    ]
    latest_order.extend(column.desc() for column in health.primary_key.columns)

    ranked = select(
        health.c.service.label("service"),
        health.c.last_heartbeat.label("last_heartbeat"),
        health.c.status.label("status"),
        health.c.meta.label("meta"),
        func.row_number()
        .over(
            partition_by=health.c.service,
            order_by=latest_order,
        )
        .label("row_number"),
    ).subquery("latest_service_health")

    rows = db.execute(
        select(
            ranked.c.service,
            ranked.c.last_heartbeat,
            ranked.c.status,
            ranked.c.meta,
        )
        .where(ranked.c.row_number == 1)
        .order_by(ranked.c.service)
    ).all()

    now = datetime.now(timezone.utc)
    services = []
    buckets = {"fresh": 0, "aging": 0, "stale": 0}

    for row in rows:
        record = row._mapping
        _decoded_meta = decode_meta(record["meta"])
        heartbeat = _as_utc(record["last_heartbeat"])

        if heartbeat is None:
            age_seconds = int(
                (now - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds()
            )
        else:
            age_seconds = max(0, int((now - heartbeat).total_seconds()))

        bucket = _bucket(age_seconds)
        buckets[bucket] += 1

        status = record["status"]
        services.append(
            {
                "service": str(record["service"] or "unknown"),
                "status": str(status or "unknown"),
                "age_seconds": age_seconds,
                "bucket": bucket,
            }
        )

    return {
        "total": len(services),
        "buckets": buckets,
        "services": services,
    }


health_roster_summary = build_health_roster
get_health_roster = build_health_roster
get_health_roster_summary = build_health_roster
service_health_roster_summary = build_health_roster


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, Integer, JSON, String
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine = None
    from sqlalchemy import create_engine

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_metadata = MetaData()
    test_health = Table(
        "service_health",
        test_metadata,
        Column("id", Integer, primary_key=True),
        Column("service", String(128), nullable=False),
        Column("last_heartbeat", DateTime(timezone=True), nullable=False),
        Column("status", String(32), nullable=False),
        Column("meta", JSON),
    )
    test_metadata.create_all(engine)

    base_time = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.execute(
            test_health.insert(),
            [
                {
                    "service": "alpha",
                    "last_heartbeat": base_time - timedelta(days=2),
                    "status": "alive",
                    "meta": {"detail": "old"},
                },
                {
                    "service": "beta",
                    "last_heartbeat": base_time - timedelta(seconds=10),
                    "status": "alive",
                    "meta": {"detail": "recent"},
                },
                {
                    "service": "gamma",
                    "last_heartbeat": base_time - timedelta(seconds=900),
                    "status": "degraded",
                    "meta": {"detail": "mid-range"},
                },
            ],
        )
        session.commit()

    def override_get_session():
        with Session(engine) as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/health/roster")
    def health_roster(db: Session = Depends(get_session)):
        return build_health_roster(db)

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/health/roster")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total"] == 3
        assert payload["buckets"]["stale"] == 1
        assert payload["buckets"]["fresh"] == 1
        assert payload["buckets"]["aging"] == 1
        assert len(payload["services"]) == 3
        for entry in payload["services"]:
            assert {"service", "status", "age_seconds", "bucket"} <= set(entry)
            assert entry["bucket"] in {"fresh", "aging", "stale"}

    print("PASS")
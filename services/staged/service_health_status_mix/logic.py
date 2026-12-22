"""Data and computation layer for the service health status mix endpoint."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import Integer, MetaData, Table, literal, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

_STATUS_KEYS = ("ok", "running", "healthy", "stale", "down", "other")


def _parse_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            try:
                return datetime.fromtimestamp(float(text), tz=timezone.utc)
            except ValueError:
                return None
    return None


def _configured_threshold(meta: Any, fallback: int) -> int:
    if not isinstance(meta, Mapping):
        if isinstance(meta, str):
            try:
                decoded = json.loads(meta)
            except (TypeError, ValueError):
                return fallback
            if isinstance(decoded, Mapping):
                meta = decoded
        else:
            return fallback

    for key in ("threshold_seconds", "heartbeat_threshold_seconds"):
        value = meta.get(key)
        if value is None:
            continue
        try:
            threshold = int(value)
        except (TypeError, ValueError):
            continue
        if threshold >= 0:
            return threshold
    return fallback


def service_health_status_mix(
    db: Session, threshold_seconds: int = 300
) -> Dict[str, Any]:
    """Summarize service heartbeat statuses and identify stale daemons."""
    if threshold_seconds is None:
        threshold_seconds = 300
    try:
        threshold_seconds = int(threshold_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("threshold_seconds must be an integer") from exc
    if threshold_seconds < 0:
        raise ValueError("threshold_seconds must be non-negative")

    table = Table(
        "service_health",
        MetaData(),
        autoload_with=db.get_bind(),
    )
    rows = db.execute(
        select(
            table.c.service,
            table.c.status,
            table.c.last_heartbeat,
            table.c.meta,
            literal(threshold_seconds, type_=Integer).label("threshold_seconds"),
        )
    ).mappings()

    generated_at = datetime.now(timezone.utc)
    status_counts: Dict[str, int] = {key: 0 for key in _STATUS_KEYS}
    stale: List[Dict[str, Any]] = []

    for row in rows:
        raw_status = row.get("status")
        status = str(raw_status).strip().lower() if raw_status is not None else "other"
        status_counts[status if status in status_counts else "other"] += 1

        heartbeat = _parse_timestamp(row.get("last_heartbeat"))
        if heartbeat is None:
            continue
        if heartbeat.tzinfo is None:
            heartbeat = heartbeat.replace(tzinfo=timezone.utc)
        else:
            heartbeat = heartbeat.astimezone(timezone.utc)

        age_seconds = max(0, int((generated_at - heartbeat).total_seconds()))
        effective_threshold = _configured_threshold(
            row.get("meta"), threshold_seconds
        )
        if age_seconds > effective_threshold:
            stale.append(
                {
                    "service": row.get("service"),
                    "status": raw_status if raw_status is not None else "other",
                    "age_seconds": age_seconds,
                }
            )

    stale.sort(key=lambda item: (item["service"] is None, str(item["service"])))
    return {
        "total": sum(status_counts.values()),
        "status_counts": status_counts,
        "stale": stale,
        "generated_at": generated_at.isoformat().replace("+00:00", "Z"),
    }


status_mix = service_health_status_mix
get_status_mix = service_health_status_mix


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text
    from sqlalchemy import create_engine, insert
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_metadata = MetaData()
    service_health = Table(
        "service_health",
        test_metadata,
        Column("service", String, primary_key=True),
        Column("status", String, nullable=False),
        Column("last_heartbeat", DateTime),
        Column("meta", Text),
    )
    test_metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with TestSession() as db:
        db.execute(
            insert(service_health),
            [
                {
                    "service": "alpha",
                    "status": "healthy",
                    "last_heartbeat": now - timedelta(seconds=10),
                    "meta": "{}",
                },
                {
                    "service": "beta",
                    "status": "healthy",
                    "last_heartbeat": now - timedelta(seconds=20),
                    "meta": "{}",
                },
                {
                    "service": "gamma",
                    "status": "healthy",
                    "last_heartbeat": now - timedelta(hours=2),
                    "meta": "{}",
                },
                {
                    "service": "delta",
                    "status": "down",
                    "last_heartbeat": now - timedelta(seconds=5),
                    "meta": "{}",
                },
            ],
        )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/service-health/status-mix")
    def status_mix_endpoint(db: Session = Depends(get_session)):
        return service_health_status_mix(db, threshold_seconds=300)

    that_app.dependency_overrides[get_session] = lambda: TestSession()
    with TestClient(that_app) as client:
        response = client.get("/api/service-health/status-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["status_counts"]["down"] == 1
        assert any(item["service"] == "gamma" for item in payload["stale"])

    print("PASS")
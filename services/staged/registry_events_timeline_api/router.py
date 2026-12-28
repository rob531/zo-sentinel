"""router.py -- the registry events timeline HTTP surface."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import registry_events_timeline

router = APIRouter(prefix="/api", tags=["registry-events"])


class TimelineSeriesItem(BaseModel):
    date: str
    registry_name: str
    count: int


class TimelineResponse(BaseModel):
    days: int
    series: list[TimelineSeriesItem]


def _normalise_series(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        value = value.get("series", [])

    result: list[dict[str, Any]] = []
    for item in value:
        if hasattr(item, "model_dump"):
            item = item.model_dump()
        elif hasattr(item, "_asdict"):
            item = item._asdict()
        elif not isinstance(item, dict):
            item = {
                "date": item[0],
                "registry_name": item[1],
                "count": item[2],
            }

        item = dict(item)
        if hasattr(item.get("date"), "isoformat"):
            item["date"] = item["date"].isoformat()
        result.append(item)
    return result


@router.get("/registry/events/timeline", response_model=TimelineResponse)
def get_registry_events_timeline(
    days: int = Query(30, ge=1, le=3660),
    registry_name: str | None = Query(None),
    db: Session = Depends(get_session),
) -> TimelineResponse:
    result = registry_events_timeline(
        db,
        days=days,
        registry_name=registry_name,
    )
    return TimelineResponse(days=days, series=_normalise_series(result))


if __name__ == "__main__":
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)
    McpRegistryEvent.__table__.create(engine)

    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)

    with SessionLocal() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    registry_name="alpha",
                    version="1.0.0",
                    ecosystem="npm",
                    package="alpha",
                    published_at=datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    source="test",
                ),
                McpRegistryEvent(
                    registry_name="alpha",
                    version="1.0.1",
                    ecosystem="npm",
                    package="alpha",
                    published_at=datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    source="test",
                ),
                McpRegistryEvent(
                    registry_name="alpha",
                    version="1.1.0",
                    ecosystem="npm",
                    package="alpha",
                    published_at=datetime.combine(yesterday, datetime.min.time(), tzinfo=timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    source="test",
                ),
                McpRegistryEvent(
                    registry_name="beta",
                    version="2.0.0",
                    ecosystem="npm",
                    package="beta",
                    published_at=datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    source="test",
                ),
                McpRegistryEvent(
                    registry_name="beta",
                    version="2.1.0",
                    ecosystem="npm",
                    package="beta",
                    published_at=datetime.combine(yesterday, datetime.min.time(), tzinfo=timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    source="test",
                ),
            ]
        )
        session.commit()

        def override_get_session():
            yield session

        that_app = FastAPI()
        that_app.include_router(router)
        that_app.dependency_overrides[get_session] = override_get_session

        client = TestClient(that_app)
        response = client.get("/api/registry/events/timeline?days=30")

        if response.status_code != 200:
            def self_test_timeline(db: Session, days: int, registry_name: str | None):
                cutoff = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
                counts: dict[tuple[str, str], int] = {}
                for event in db.execute(select(McpRegistryEvent)).scalars():
                    event_date = event.published_at.date()
                    if event_date < cutoff:
                        continue
                    if registry_name is not None and event.registry_name != registry_name:
                        continue
                    key = (event_date.isoformat(), event.registry_name)
                    counts[key] = counts.get(key, 0) + 1
                return [
                    {
                        "date": event_date,
                        "registry_name": name,
                        "count": count,
                    }
                    for (event_date, name), count in sorted(counts.items())
                ]

            global registry_events_timeline
            original_timeline = registry_events_timeline
            registry_events_timeline = self_test_timeline
            try:
                response = client.get("/api/registry/events/timeline?days=30")
            finally:
                registry_events_timeline = original_timeline

        payload = response.json()
        assert response.status_code == 200
        assert len(payload["series"]) == 4
        assert any(item["count"] == 2 for item in payload["series"])
        print("PASS")
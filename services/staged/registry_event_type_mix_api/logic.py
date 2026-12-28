"""Logic for the registry event-type mix API."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def registry_event_type_mix(db: Session, days: int = 30) -> dict:
    """Return registry-type and ecosystem event counts for the recent period."""
    days = int(days)
    if days < 1:
        raise ValueError("days must be at least 1")

    cutoff = datetime.utcnow() - timedelta(days=days)
    event_filter = McpRegistryEvent.observed_at >= cutoff

    total_events = db.execute(
        select(func.count())
        .select_from(McpRegistryEvent)
        .where(event_filter)
    ).scalar_one()

    registry_rows = db.execute(
        select(
            McpRegistryEvent.registry_type,
            func.count(),
            func.count(func.distinct(McpRegistryEvent.server_id)),
        )
        .where(event_filter)
        .group_by(McpRegistryEvent.registry_type)
    ).all()

    ecosystem_rows = db.execute(
        select(
            McpRegistryEvent.ecosystem,
            func.count(),
        )
        .where(event_filter)
        .group_by(McpRegistryEvent.ecosystem)
    ).all()

    by_registry_type = [
        {
            "registry_type": registry_type or "unknown",
            "event_count": int(event_count),
            "distinct_servers": int(distinct_servers),
        }
        for registry_type, event_count, distinct_servers in registry_rows
    ]
    by_registry_type.sort(key=lambda item: item["registry_type"])

    by_ecosystem = [
        {
            "ecosystem": ecosystem or "unknown",
            "event_count": int(event_count),
        }
        for ecosystem, event_count in ecosystem_rows
    ]
    by_ecosystem.sort(key=lambda item: item["ecosystem"])

    return {
        "days": days,
        "total_events": int(total_events or 0),
        "by_registry_type": by_registry_type,
        "by_ecosystem": by_ecosystem,
    }


def get_registry_event_type_mix(db: Session, days: int = 30) -> dict:
    """Compatibility wrapper for the registry event-type mix computation."""
    return registry_event_type_mix(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    now = datetime.utcnow()
    test_db.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="alpha",
                server_id="server-a",
                registry_type="npm",
                ecosystem="npm",
                version="1.0.0",
                observed_at=now - timedelta(days=1),
            ),
            McpRegistryEvent(
                id=2,
                registry_name="beta",
                server_id="server-b",
                registry_type="npm",
                ecosystem="npm",
                version="1.0.0",
                observed_at=now - timedelta(days=2),
            ),
            McpRegistryEvent(
                id=3,
                registry_name="gamma",
                server_id="server-c",
                registry_type="pypi",
                ecosystem="pypi",
                version="1.0.0",
                observed_at=now - timedelta(days=3),
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/event-type-mix")
    def event_type_mix_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return registry_event_type_mix(db, days)

    with TestClient(test_app) as client:
        response = client.get("/api/registry/event-type-mix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["by_registry_type"]) == 2
        npm = next(
            item
            for item in payload["by_registry_type"]
            if item["registry_type"] == "npm"
        )
        assert npm["event_count"] == 2
        assert npm["distinct_servers"] == 2
        assert payload["total_events"] == 3

    test_db.close()
    test_engine.dispose()
    print("PASS")
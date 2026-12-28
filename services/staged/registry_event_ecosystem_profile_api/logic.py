"""Data and computation for the registry event ecosystem profile endpoint."""
from __future__ import annotations

from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Dict, Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def _normalise_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None

    if result.tzinfo is not None:
        result = result.astimezone(timezone.utc).replace(tzinfo=None)
    return result


def _median_observation_days(rows: Iterable[Any]) -> float:
    deltas: list[float] = []
    for published_at, observed_at in rows:
        published = _normalise_datetime(published_at)
        observed = _normalise_datetime(observed_at)
        if published is None or observed is None:
            continue
        deltas.append((observed - published).total_seconds() / 86400.0)
    return float(median(deltas)) if deltas else 0.0


def registry_event_ecosystem_profile(db: Session) -> Dict[str, Any]:
    """Profile published registry events by ecosystem, registry and host."""
    total_events, distinct_servers = db.execute(
        select(
            func.count(McpRegistryEvent.id),
            func.count(func.distinct(McpRegistryEvent.server_id)),
        )
    ).one()

    grouped_rows = db.execute(
        select(
            McpRegistryEvent.registry_type,
            McpRegistryEvent.ecosystem,
            func.count(McpRegistryEvent.id),
            func.count(func.distinct(McpRegistryEvent.server_id)),
        )
        .group_by(McpRegistryEvent.registry_type, McpRegistryEvent.ecosystem)
        .order_by(McpRegistryEvent.registry_type, McpRegistryEvent.ecosystem)
    ).all()

    by_ecosystem = [
        {
            "registry_type": registry_type or "unknown",
            "ecosystem": ecosystem or "unknown",
            "events": int(events),
            "servers": int(servers),
        }
        for registry_type, ecosystem, events, servers in grouped_rows
    ]

    registry_rows = db.execute(
        select(
            McpRegistryEvent.registry_name,
            func.count(McpRegistryEvent.id),
        )
        .group_by(McpRegistryEvent.registry_name)
        .order_by(
            func.count(McpRegistryEvent.id).desc(),
            McpRegistryEvent.registry_name.asc(),
        )
        .limit(20)
    ).all()

    top_registries = [
        {"registry_name": registry_name or "unknown", "events": int(events)}
        for registry_name, events in registry_rows
    ]

    event_rows = db.execute(
        select(
            McpRegistryEvent.remote_host,
            McpRegistryEvent.published_at,
            McpRegistryEvent.observed_at,
        )
    ).all()

    remote_hosts = {
        remote_host.strip()
        for remote_host, _, _ in event_rows
        if remote_host is not None and remote_host.strip()
    }
    median_days = _median_observation_days(
        (published_at, observed_at)
        for _, published_at, observed_at in event_rows
    )

    return {
        "total_events": int(total_events or 0),
        "distinct_servers": int(distinct_servers or 0),
        "by_ecosystem": by_ecosystem,
        "top_registries": top_registries,
        "distinct_remote_hosts": len(remote_hosts),
        "median_publish_to_observation_days": median_days,
    }


# Keep common service-layer names available to thin routers.
get_registry_event_ecosystem_profile = registry_event_ecosystem_profile
ecosystem_profile = registry_event_ecosystem_profile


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
    McpRegistryEvent.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    test_db = SessionLocal()
    test_db.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="npm",
                version="1.0.0",
                server_id="server-a",
                published_at=datetime(2024, 1, 1),
                remote_host="registry-a.example",
                remote_path="/server-a",
                registry_type="npm",
                ecosystem="npm",
                package="server-a",
                source="registry",
                observed_at=datetime(2024, 1, 3),
            ),
            McpRegistryEvent(
                id=2,
                registry_name="npm",
                version="1.1.0",
                server_id="server-a",
                published_at=datetime(2024, 1, 2),
                remote_host="registry-b.example",
                remote_path="/server-a",
                registry_type="npm",
                ecosystem="npm",
                package="server-a",
                source="registry",
                observed_at=datetime(2024, 1, 5),
            ),
            McpRegistryEvent(
                id=3,
                registry_name="npm",
                version="2.0.0",
                server_id="server-b",
                published_at=datetime(2024, 1, 3),
                remote_host="registry-b.example",
                remote_path="/server-b",
                registry_type="npm",
                ecosystem="npm",
                package="server-b",
                source="registry",
                observed_at=datetime(2024, 1, 4),
            ),
            McpRegistryEvent(
                id=4,
                registry_name="pypi",
                version="1.0.0",
                server_id="server-b",
                published_at=datetime(2024, 1, 4),
                remote_host="registry-a.example",
                remote_path="/server-b",
                registry_type="pypi",
                ecosystem="pypi",
                package="server-b",
                source="registry",
                observed_at=datetime(2024, 1, 6),
            ),
        ]
    )
    test_db.commit()
    test_db.close()

    test_app = FastAPI()

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/events-ecosystem-profile")
    def events_ecosystem_profile(db: Session = Depends(get_session)):
        return registry_event_ecosystem_profile(db)

    with TestClient(test_app) as client:
        response = client.get("/api/registry/events-ecosystem-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_events"] == 4
        assert payload["distinct_servers"] == 2
        assert len(payload["by_ecosystem"]) == 2
        npm_group = next(
            group for group in payload["by_ecosystem"] if group["ecosystem"] == "npm"
        )
        assert npm_group["events"] == 3
        assert payload["distinct_remote_hosts"] == 2

    print("PASS")
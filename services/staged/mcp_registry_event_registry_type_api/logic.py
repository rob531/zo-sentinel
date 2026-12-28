"""Data and computation layer for MCP registry-event type distribution."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def registry_type_distribution(db: Session) -> Dict[str, Any]:
    """Return registry-event counts grouped by registry type."""
    rows = db.execute(
        select(
            McpRegistryEvent.registry_type,
            func.count(McpRegistryEvent.id).label("events"),
            func.count(func.distinct(McpRegistryEvent.registry_name)).label(
                "distinct_registries"
            ),
            func.count(func.distinct(McpRegistryEvent.server_id)).label(
                "distinct_servers"
            ),
            func.max(McpRegistryEvent.published_at).label("last_published_at"),
        )
        .group_by(McpRegistryEvent.registry_type)
        .order_by(McpRegistryEvent.registry_type)
    ).all()

    registry_types: List[Dict[str, Any]] = []
    total_events = 0

    for registry_type, events, distinct_registries, distinct_servers, last_published_at in rows:
        event_count = int(events or 0)
        total_events += event_count
        registry_types.append(
            {
                "registry_type": registry_type or "unknown",
                "events": event_count,
                "distinct_registries": int(distinct_registries or 0),
                "distinct_servers": int(distinct_servers or 0),
                "last_published_at": last_published_at,
            }
        )

    return {"registry_types": registry_types, "total_events": total_events}


def get_registry_type_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the registry-type distribution query."""
    return registry_type_distribution(db)


if __name__ == "__main__":
    from datetime import datetime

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
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()

    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="alpha-registry",
                version="1.0.0",
                server_id="server-a",
                published_at=datetime(2025, 1, 1, 12, 0, 0),
                registry_type="npm",
                ecosystem="node",
                package="alpha",
            ),
            McpRegistryEvent(
                id=2,
                registry_name="alpha-registry",
                version="1.1.0",
                server_id="server-b",
                published_at=datetime(2025, 1, 2, 12, 0, 0),
                registry_type="npm",
                ecosystem="node",
                package="beta",
            ),
            McpRegistryEvent(
                id=3,
                registry_name="beta-registry",
                version="2.0.0",
                server_id="server-c",
                published_at=datetime(2025, 1, 3, 12, 0, 0),
                registry_type="pypi",
                ecosystem="python",
                package="gamma",
            ),
            McpRegistryEvent(
                id=4,
                registry_name="beta-registry",
                version="2.1.0",
                server_id="server-d",
                published_at=datetime(2025, 1, 4, 12, 0, 0),
                registry_type="npm",
                ecosystem="node",
                package="delta",
            ),
        ]
    )
    session.commit()

    def override_get_session():
        yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/mcp/registry-events/registry-type")
    def registry_type_endpoint(db: Session = Depends(get_session)):
        return registry_type_distribution(db)

    response = TestClient(that_app).get(
        "/api/mcp/registry-events/registry-type"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 4
    npm = next(
        item for item in payload["registry_types"] if item["registry_type"] == "npm"
    )
    assert npm["events"] == 3
    print("PASS")
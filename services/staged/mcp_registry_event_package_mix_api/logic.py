"""Logic for registry-event package mix queries over the real application store."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def package_mix(db: Session, limit: int) -> List[Dict[str, Any]]:
    """Return the most frequent non-null packages and their registry metrics."""
    rows = db.execute(
        select(
            McpRegistryEvent.package,
            func.count().label("event_count"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label("server_count"),
            func.max(McpRegistryEvent.published_at).label("latest_published_at"),
        )
        .where(McpRegistryEvent.package.is_not(None))
        .group_by(McpRegistryEvent.package)
        .order_by(func.count().desc())
        .limit(limit)
    ).all()

    return [
        {
            "package": package,
            "event_count": int(event_count),
            "server_count": int(server_count),
            "latest_published_at": latest_published_at,
        }
        for package, event_count, server_count, latest_published_at in rows
    ]


def get_package_mix(db: Session, limit: int) -> List[Dict[str, Any]]:
    """Compatibility alias for callers using the endpoint-style name."""
    return package_mix(db, limit)


def total_registry_events(db: Session) -> int:
    """Count all registry events, including events without a package value."""
    return int(db.execute(select(func.count()).select_from(McpRegistryEvent)).scalar() or 0)


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="registry-a",
                version="1.0.0",
                server_id="server-a",
                published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                package="p1",
            ),
            McpRegistryEvent(
                id=2,
                registry_name="registry-a",
                version="1.0.1",
                server_id="server-b",
                published_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                package="p1",
            ),
            McpRegistryEvent(
                id=3,
                registry_name="registry-b",
                version="2.0.0",
                server_id="server-c",
                published_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                package="p2",
            ),
            McpRegistryEvent(
                id=4,
                registry_name="registry-b",
                version="2.0.1",
                server_id="server-d",
                published_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
                package=None,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry-events/package-mix")
    def package_mix_endpoint(limit: int = 20, db: Session = Depends(get_session)):
        return {
            "total_events": total_registry_events(db),
            "packages": package_mix(db, limit),
        }

    response = TestClient(test_app).get(
        "/api/registry-events/package-mix", params={"limit": 10}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["packages"][0]["package"] == "p1", body
    assert body["packages"][0]["event_count"] == 2, body
    assert all(item["package"] is not None for item in body["packages"]), body
    print("PASS")
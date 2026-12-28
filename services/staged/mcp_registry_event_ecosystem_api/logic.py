"""Data and computation layer for registry ecosystem event summaries."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def get_ecosystem_events(db: Session, days: int = 30) -> List[Dict[str, Any]]:
    """Return per-ecosystem event counts within the requested recent window."""
    window_days = max(1, min(365, int(days)))
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
    ecosystem = func.lower(func.coalesce(McpRegistryEvent.ecosystem, "unknown"))

    rows = db.execute(
        select(
            ecosystem.label("ecosystem"),
            func.count(func.distinct(McpRegistryEvent.package)).label("package_count"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label("server_count"),
            func.count(McpRegistryEvent.id).label("event_count"),
            func.max(McpRegistryEvent.published_at).label("last_published_at"),
        )
        .where(McpRegistryEvent.published_at >= cutoff)
        .group_by(ecosystem)
    ).all()

    result: List[Dict[str, Any]] = []
    for row in rows:
        last_published_at = row.last_published_at
        if last_published_at is not None:
            last_published_at = last_published_at.isoformat()
        result.append(
            {
                "ecosystem": row.ecosystem,
                "package_count": int(row.package_count or 0),
                "server_count": int(row.server_count or 0),
                "event_count": int(row.event_count or 0),
                "last_published_at": last_published_at,
            }
        )

    result.sort(key=lambda item: (-item["event_count"], item["ecosystem"]))
    return result


def get_ecosystem_metrics(db: Session, days: int = 30) -> List[Dict[str, Any]]:
    """Compatibility alias for the ecosystem event summary query."""
    return get_ecosystem_events(db, days)


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestSession()

    now = datetime.now(timezone.utc)
    test_db.add_all(
        [
            McpRegistryEvent(
                registry_name="registry-one",
                ecosystem="NPM",
                package="package-one",
                server_id="server-one",
                published_at=now - timedelta(days=1),
            ),
            McpRegistryEvent(
                registry_name="registry-two",
                ecosystem="PyPI",
                package="package-two",
                server_id="server-two",
                published_at=now - timedelta(days=2),
            ),
            McpRegistryEvent(
                registry_name="registry-three",
                ecosystem=None,
                package="package-three",
                server_id="server-three",
                published_at=now - timedelta(days=3),
            ),
            McpRegistryEvent(
                registry_name="registry-old",
                ecosystem="NPM",
                package="old-package",
                server_id="old-server",
                published_at=now - timedelta(days=60),
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/events/ecosystem")
    def ecosystem_endpoint(days: int = 30):
        return {"days": days, "ecosystems": get_ecosystem_events(test_db, days)}

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/registry/events/ecosystem?days=30")
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["ecosystems"]) == 3
    assert any(item["ecosystem"] == "unknown" for item in payload["ecosystems"])
    assert any(
        item["ecosystem"] == "npm" and item["package_count"] == 1
        for item in payload["ecosystems"]
    )
    print("PASS")
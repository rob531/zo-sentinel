"""logic.py -- registry event version-publish computation layer.

Reads the real application registry-event table through the application SQLAlchemy
session and computes per-registry publication summaries.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def registry_version_publish(
    db: Session,
    days: int = 30,
    registry_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return publication summaries for registry events in the requested window."""
    day_count = max(0, int(days))
    cutoff = datetime.now(timezone.utc) - timedelta(days=day_count)

    statement = select(
        McpRegistryEvent.registry_name,
        McpRegistryEvent.version,
        McpRegistryEvent.server_id,
        McpRegistryEvent.published_at,
    )
    if registry_name is not None:
        statement = statement.where(McpRegistryEvent.registry_name == registry_name)

    rows = db.execute(statement).all()
    grouped: Dict[str, Dict[str, Any]] = {}

    for row_registry_name, row_version, row_server_id, row_published_at in rows:
        if row_published_at is None:
            continue
        published_at = _as_utc(row_published_at)
        if published_at < cutoff:
            continue

        name = row_registry_name or "unknown"
        entry = grouped.setdefault(
            name,
            {
                "registry_name": name,
                "versions": set(),
                "servers": set(),
                "latest_published_at": None,
                "event_count": 0,
            },
        )
        entry["event_count"] += 1
        if row_version is not None:
            entry["versions"].add(row_version)
        if row_server_id is not None:
            entry["servers"].add(row_server_id)
        if (
            entry["latest_published_at"] is None
            or published_at > entry["latest_published_at"]
        ):
            entry["latest_published_at"] = published_at

    output: List[Dict[str, Any]] = []
    for name in sorted(grouped):
        entry = grouped[name]
        latest = entry["latest_published_at"]
        output.append(
            {
                "registry_name": name,
                "version_count": len(entry["versions"]),
                "server_count": len(entry["servers"]),
                "latest_published_at": latest.isoformat() if latest else None,
                "event_count": entry["event_count"],
            }
        )
    return output


def get_registry_version_publish(
    db: Session,
    days: int = 30,
    registry_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Compatibility alias for the registry version-publish computation."""
    return registry_version_publish(db, days=days, registry_name=registry_name)


def compute_registry_version_publish(
    db: Session,
    days: int = 30,
    registry_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Compatibility alias for the registry version-publish computation."""
    return registry_version_publish(db, days=days, registry_name=registry_name)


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

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="alpha",
                    version="1.0.0",
                    server_id="alpha-1",
                    published_at=now - timedelta(days=1),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="alpha",
                    version="2.0.0",
                    server_id="alpha-2",
                    published_at=now - timedelta(days=2),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="beta",
                    version="1.0.0",
                    server_id="beta-1",
                    published_at=now - timedelta(days=3),
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="gamma",
                    version="3.0.0",
                    server_id="gamma-1",
                    published_at=now - timedelta(days=4),
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/api/registry/events/version-publish")
    def version_publish_endpoint(
        days: int = 30,
        registry_name: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return {
            "days": days,
            "registry_name": registry_name,
            "registries": registry_version_publish(
                db, days=days, registry_name=registry_name
            ),
        }

    response = TestClient(that_app).get(
        "/api/registry/events/version-publish", params={"days": 7}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["days"] == 7
    assert any(item["registry_name"] == "alpha" for item in payload["registries"])
    alpha = next(item for item in payload["registries"] if item["registry_name"] == "alpha")
    assert alpha["version_count"] == 2
    assert alpha["server_count"] == 2
    print("PASS")
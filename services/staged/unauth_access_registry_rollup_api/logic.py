"""Logic for the unauthenticated access registry rollup service."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


def get_unauth_access_rollup(db: Session) -> dict[str, Any]:
    """Build the registry rollup from real application tables."""
    source_rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            func.count(func.distinct(McpUnauthAccess.server_id)),
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .group_by(McpServerRegistry.registry_source)
    ).all()

    unauth_rows = db.execute(
        select(
            McpUnauthAccess.unauth_access,
            func.count(func.distinct(McpUnauthAccess.server_id)),
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .group_by(McpUnauthAccess.unauth_access)
    ).all()

    recent_rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpServerRegistry.name,
            McpUnauthAccess.url,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .order_by(
            McpUnauthAccess.updated_at.is_(None).asc(),
            McpUnauthAccess.updated_at.desc(),
            McpUnauthAccess.server_id.asc(),
        )
        .limit(10)
    ).all()

    by_source = [
        {"registry_source": registry_source or "unknown", "count": int(count)}
        for registry_source, count in source_rows
    ]
    by_source.sort(key=lambda item: (-item["count"], item["registry_source"]))

    by_unauth_access = [
        {"unauth_access": unauth_access or "unknown", "count": int(count)}
        for unauth_access, count in unauth_rows
    ]
    by_unauth_access.sort(key=lambda item: (-item["count"], item["unauth_access"]))

    recently_updated = [
        {
            "server_id": server_id,
            "name": name,
            "url": url,
            "unauth_access": unauth_access,
            "source": source,
            "updated_at": updated_at,
        }
        for server_id, name, url, unauth_access, source, updated_at in recent_rows
    ]

    return {
        "total_servers": sum(item["count"] for item in by_source),
        "by_source": by_source,
        "by_unauth_access": by_unauth_access,
        "recently_updated": recently_updated,
    }


def get_rollup(db: Session) -> dict[str, Any]:
    """Compatibility alias for the rollup computation."""
    return get_unauth_access_rollup(db)


def _self_test() -> None:
    from datetime import datetime, timedelta, timezone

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
    McpServerRegistry.__table__.create(bind=engine, checkfirst=True)
    McpUnauthAccess.__table__.create(bind=engine, checkfirst=True)

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = datetime.now(timezone.utc)

    with session_factory() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Server One",
                    registry_source="alpha",
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Server Two",
                    registry_source="alpha",
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Server Three",
                    registry_source="beta",
                    risk_tier="high",
                ),
                McpUnauthAccess(
                    server_id="server-1",
                    url="http://server-1.example",
                    unauth_access="enabled",
                    source="scanner",
                    updated_at=now,
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="http://server-2.example",
                    unauth_access="enabled",
                    source="scanner",
                    updated_at=now - timedelta(minutes=1),
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="http://server-3.example",
                    unauth_access="disabled",
                    source="registry",
                    updated_at=now - timedelta(minutes=2),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/unauth-access/rollup")
    def rollup_endpoint(db: Session = Depends(get_session)) -> dict[str, Any]:
        return get_unauth_access_rollup(db)

    def override_get_session():
        with session_factory() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/unauth-access/rollup")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 3
        assert sum(item["count"] for item in payload["by_source"]) == 3

    print("PASS")


if __name__ == "__main__":
    _self_test()
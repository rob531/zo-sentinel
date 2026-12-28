"""logic.py -- remote-host event distribution over the real registry event store."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import DateTime, Integer, bindparam, text
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_PROFILE_SQL = text(
    """
    SELECT
        remote_host,
        COUNT(*) AS events,
        COUNT(DISTINCT server_id) AS servers,
        COUNT(DISTINCT ecosystem) AS ecosystems,
        COUNT(DISTINCT package) AS packages
    FROM mcp_registry_events
    WHERE observed_at >= :cutoff
    GROUP BY remote_host
    ORDER BY events DESC, remote_host ASC
    LIMIT :limit
    """
).bindparams(
    bindparam("cutoff", type_=DateTime(timezone=True)),
    bindparam("limit", type_=Integer()),
)

_TOTAL_SQL = text(
    """
    SELECT COUNT(*) AS total_events
    FROM mcp_registry_events
    WHERE observed_at >= :cutoff
    """
).bindparams(bindparam("cutoff", type_=DateTime(timezone=True)))


def get_remote_host_profile(db: Session, days: int) -> Dict[str, object]:
    """Return the total event count and the top 50 remote-host distribution."""
    if days < 0:
        raise ValueError("days must be non-negative")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    total = db.execute(
        _TOTAL_SQL.bindparams(cutoff=cutoff)
    ).scalar_one()

    rows = db.execute(
        _PROFILE_SQL.bindparams(cutoff=cutoff, limit=50)
    ).mappings()

    hosts: List[Dict[str, object]] = [
        {
            "remote_host": row["remote_host"] if row["remote_host"] is not None else "unknown",
            "events": int(row["events"]),
            "servers": int(row["servers"]),
            "ecosystems": int(row["ecosystems"]),
            "packages": int(row["packages"]),
        }
        for row in rows
    ]

    return {"total_events": int(total or 0), "hosts": hosts}


remote_host_profile = get_remote_host_profile
query_remote_host_profile = get_remote_host_profile
fetch_remote_host_profile = get_remote_host_profile
remote_host_distribution = get_remote_host_profile
get_remote_host_distribution = get_remote_host_profile


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    class RemoteHostOut(BaseModel):
        remote_host: str
        events: int
        servers: int
        ecosystems: int
        packages: int

    class RemoteHostProfileResponse(BaseModel):
        days: int
        total_events: int
        hosts: List[RemoteHostOut]

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with test_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE mcp_registry_events (
                    registry_name TEXT,
                    version TEXT,
                    server_id TEXT,
                    published_at TIMESTAMP,
                    remote_host TEXT,
                    remote_path TEXT,
                    registry_type TEXT,
                    ecosystem TEXT,
                    package TEXT,
                    source TEXT,
                    observed_at TIMESTAMP NOT NULL
                )
                """
            )
        )

    observed_at = datetime.now(timezone.utc)
    with TestingSession() as session:
        session.execute(
            text(
                """
                INSERT INTO mcp_registry_events (
                    registry_name, version, server_id, published_at, remote_host,
                    remote_path, registry_type, ecosystem, package, source, observed_at
                ) VALUES (
                    :registry_name, :version, :server_id, :published_at, :remote_host,
                    :remote_path, :registry_type, :ecosystem, :package, :source, :observed_at
                )
                """
            ),
            [
                {
                    "registry_name": "registry-a",
                    "version": "1.0.0",
                    "server_id": "server-1",
                    "published_at": observed_at,
                    "remote_host": "host-a.example",
                    "remote_path": "/mcp",
                    "registry_type": "npm",
                    "ecosystem": "npm",
                    "package": "package-a",
                    "source": "test",
                    "observed_at": observed_at,
                },
                {
                    "registry_name": "registry-b",
                    "version": "2.0.0",
                    "server_id": "server-2",
                    "published_at": observed_at,
                    "remote_host": "host-a.example",
                    "remote_path": "/tools",
                    "registry_type": "pypi",
                    "ecosystem": "pypi",
                    "package": "package-b",
                    "source": "test",
                    "observed_at": observed_at,
                },
                {
                    "registry_name": "registry-c",
                    "version": "3.0.0",
                    "server_id": "server-3",
                    "published_at": observed_at,
                    "remote_host": "host-b.example",
                    "remote_path": "/mcp",
                    "registry_type": "npm",
                    "ecosystem": "npm",
                    "package": "package-a",
                    "source": "test",
                    "observed_at": observed_at,
                },
            ],
        )
        session.commit()

    local_app = FastAPI()

    def override_get_session():
        with TestingSession() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get(
        "/api/registry-events/remote-hosts",
        response_model=RemoteHostProfileResponse,
    )
    def remote_hosts(days: int = 30, db: Session = Depends(get_session)):
        profile = get_remote_host_profile(db, days)
        return {
            "days": days,
            "total_events": profile["total_events"],
            "hosts": profile["hosts"],
        }

    with TestClient(local_app) as client:
        response = client.get("/api/registry-events/remote-hosts?days=7")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["hosts"]) == 2
        assert payload["hosts"][0]["remote_host"] == "host-a.example"
        assert payload["hosts"][0]["events"] == 2
        assert payload["hosts"][0]["servers"] == 2
        assert all(
            {"events", "servers", "ecosystems"}.issubset(host)
            for host in payload["hosts"]
        )

    print("PASS")
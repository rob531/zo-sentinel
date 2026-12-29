"""logic.py -- unauthenticated MCP access host distribution service."""

from __future__ import annotations

from typing import Any, Dict, List, Set
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def _host_from_url(url: str | None) -> str | None:
    """Return a normalized hostname from a URL, or None for an invalid URL."""
    if not url:
        return None
    try:
        hostname = urlparse(url).hostname
    except ValueError:
        return None
    if not hostname:
        return None
    return hostname.lower()


def get_host_distribution(db: Session, limit: int = 100) -> Dict[str, Any]:
    """Return the top hosts by distinct server count and access classes."""
    rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.url,
            McpUnauthAccess.unauth_access,
        )
    ).all()

    servers_by_host: Dict[str, Set[Any]] = {}
    classes_by_host: Dict[str, Set[str]] = {}
    all_servers: Set[Any] = set()

    for server_id, url, unauth_access in rows:
        host = _host_from_url(url)
        if host is None:
            continue

        servers_by_host.setdefault(host, set()).add(server_id)
        all_servers.add(server_id)
        classes_by_host.setdefault(host, set()).add(
            str(unauth_access) if unauth_access is not None else "unknown"
        )

    ordered_hosts = sorted(
        servers_by_host,
        key=lambda host: (-len(servers_by_host[host]), host),
    )

    if limit < 0:
        limited_hosts: List[str] = []
    else:
        limited_hosts = ordered_hosts[:limit]

    hosts = [
        {
            "host": host,
            "servers": len(servers_by_host[host]),
            "unauth_access_classes": sorted(classes_by_host[host]),
        }
        for host in limited_hosts
    ]

    return {
        "hosts": hosts,
        "total_servers": len(all_servers),
        "limit": limit,
    }


def get_unauth_access_hosts(db: Session, limit: int = 100) -> Dict[str, Any]:
    """Compatibility wrapper for the host-distribution query."""
    return get_host_distribution(db, limit)


def unauth_access_host_distribution(
    db: Session, limit: int = 100
) -> Dict[str, Any]:
    """Compatibility wrapper for the host-distribution query."""
    return get_host_distribution(db, limit)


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
    McpUnauthAccess.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = SessionLocal()
    db.add_all(
        [
            McpUnauthAccess(
                server_id="server-1",
                url="https://alpha.example/mcp",
                unauth_access="public",
                source="test",
            ),
            McpUnauthAccess(
                server_id="server-2",
                url="https://alpha.example/other",
                unauth_access="public",
                source="test",
            ),
            McpUnauthAccess(
                server_id="server-3",
                url="https://beta.example/mcp",
                unauth_access="restricted",
                source="test",
            ),
        ]
    )
    db.commit()

    self_test_app = FastAPI()

    def override_get_session():
        yield db

    self_test_app.dependency_overrides[get_session] = override_get_session

    @self_test_app.get("/api/unauth-access/hosts")
    def unauth_access_hosts(
        limit: int = 100,
        session: Session = Depends(get_session),
    ):
        return get_host_distribution(session, limit)

    response = TestClient(self_test_app).get(
        "/api/unauth-access/hosts", params={"limit": 10}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["hosts"][0]["host"] == "alpha.example"
    assert payload["hosts"][0]["servers"] == 2
    assert payload["total_servers"] == 3
    assert payload["limit"] == 10

    db.close()
    print("PASS")
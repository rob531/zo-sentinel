"""logic.py -- remote-host depth aggregation over real registry events."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def _iso_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def remote_host_depth(db: Session) -> Dict[str, Any]:
    """Return distinct remote paths, registry types, and publication bounds by host."""
    rows = db.execute(
        select(
            McpRegistryEvent.remote_host,
            McpRegistryEvent.remote_path,
            McpRegistryEvent.registry_type,
            McpRegistryEvent.ecosystem,
            McpRegistryEvent.published_at,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "paths": set(),
            "registry_types": set(),
            "ecosystems": set(),
            "published": [],
        }
    )

    for remote_host, remote_path, registry_type, ecosystem, published_at in rows:
        host = remote_host if remote_host is not None else "unknown"
        bucket = grouped[host]
        if remote_path is not None:
            bucket["paths"].add(remote_path)
        if registry_type is not None:
            bucket["registry_types"].add(registry_type)
        if ecosystem is not None:
            bucket["ecosystems"].add(ecosystem)
        if published_at is not None:
            bucket["published"].append(published_at)

    hosts: List[Dict[str, Any]] = []
    for host in sorted(grouped):
        bucket = grouped[host]
        published = bucket["published"]
        hosts.append(
            {
                "remote_host": host,
                "path_count": len(bucket["paths"]),
                "registry_types": sorted(bucket["registry_types"]),
                "ecosystems": sorted(bucket["ecosystems"]),
                "first_published": _iso_timestamp(min(published)) if published else None,
                "last_published": _iso_timestamp(max(published)) if published else None,
            }
        )

    return {"hosts": hosts, "total_hosts": len(hosts)}


compute_remote_host_depth = remote_host_depth


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-a",
                    version="1.0.0",
                    remote_host="host-a",
                    remote_path="/one",
                    registry_type="npm",
                    ecosystem="npm",
                    published_at=datetime(2024, 1, 1),
                    observed_at=datetime(2024, 1, 1),
                    package="package-a",
                    source="test",
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-a",
                    version="1.0.1",
                    remote_host="host-a",
                    remote_path="/two",
                    registry_type="npm",
                    ecosystem="npm",
                    published_at=datetime(2024, 1, 2),
                    observed_at=datetime(2024, 1, 2),
                    package="package-a",
                    source="test",
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-b",
                    version="2.0.0",
                    remote_host="host-b",
                    remote_path="/three",
                    registry_type="pypi",
                    ecosystem="python",
                    published_at=datetime(2024, 1, 3),
                    observed_at=datetime(2024, 1, 3),
                    package="package-b",
                    source="test",
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="registry-c",
                    version="3.0.0",
                    remote_host=None,
                    remote_path="/four",
                    registry_type="npm",
                    ecosystem="npm",
                    published_at=datetime(2024, 1, 4),
                    observed_at=datetime(2024, 1, 4),
                    package="package-c",
                    source="test",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/events/remote-host-depth")
    def remote_host_depth_endpoint(db: Session = Depends(get_session)):
        return remote_host_depth(db)

    with TestClient(test_app) as client:
        response = client.get("/api/registry/events/remote-host-depth")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_hosts"] == 3
        hosts = {item["remote_host"]: item for item in payload["hosts"]}
        assert "unknown" in hosts
        assert hosts["host-a"]["path_count"] == 2

    print("PASS")
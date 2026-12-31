"""logic.py -- remote-host cardinality computations for registry events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpRegistryEvent


def remote_host_cardinality(db: Session) -> Dict[str, Any]:
    """Compute cardinality statistics over real registry events."""
    rows = db.execute(
        select(
            McpRegistryEvent.remote_host,
            McpRegistryEvent.remote_path,
            McpRegistryEvent.package,
            McpRegistryEvent.registry_type,
            McpRegistryEvent.server_id,
        )
    ).all()

    hosts: Dict[str, int] = {}
    host_registry_types: Dict[str, set[str]] = {}
    host_server_ids: Dict[str, set[str]] = {}
    remote_paths = set()
    packages = set()
    missing_remote_host = 0

    for remote_host, remote_path, package, registry_type, server_id in rows:
        if remote_host is None or remote_host == "":
            missing_remote_host += 1
        else:
            host = str(remote_host)
            hosts[host] = hosts.get(host, 0) + 1
            host_registry_types.setdefault(host, set())
            host_server_ids.setdefault(host, set())
            if registry_type is not None and registry_type != "":
                host_registry_types[host].add(str(registry_type))
            if server_id is not None and server_id != "":
                host_server_ids[host].add(str(server_id))

        if remote_path is not None and remote_path != "":
            remote_paths.add(str(remote_path))
        if package is not None and package != "":
            packages.add(str(package))

    top_remote_hosts = [
        {
            "remote_host": host,
            "count": count,
            "registry_types": sorted(host_registry_types.get(host, set())),
            "server_ids": sorted(host_server_ids.get(host, set())),
        }
        for host, count in sorted(hosts.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {
        "total_events": len(rows),
        "distinct_remote_hosts": len(hosts),
        "distinct_remote_paths": len(remote_paths),
        "distinct_packages": len(packages),
        "events_missing_remote_host": missing_remote_host,
        "top_remote_hosts": top_remote_hosts,
    }


get_remote_host_cardinality = remote_host_cardinality


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-a",
                    version="1.0.0",
                    server_id="server-1",
                    published_at=datetime(2024, 1, 1),
                    remote_host="host-a",
                    remote_path="/one",
                    registry_type="npm",
                    ecosystem="npm",
                    package="pkg-one",
                    source="fixture",
                    observed_at=datetime(2024, 1, 1),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-a",
                    version="1.0.1",
                    server_id="server-1",
                    published_at=datetime(2024, 1, 2),
                    remote_host="host-a",
                    remote_path="/two",
                    registry_type="npm",
                    ecosystem="npm",
                    package="pkg-two",
                    source="fixture",
                    observed_at=datetime(2024, 1, 2),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-a",
                    version="1.0.2",
                    server_id="server-2",
                    published_at=datetime(2024, 1, 3),
                    remote_host="host-a",
                    remote_path="/three",
                    registry_type="pypi",
                    ecosystem="pypi",
                    package="pkg-three",
                    source="fixture",
                    observed_at=datetime(2024, 1, 3),
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="registry-b",
                    version="2.0.0",
                    server_id="server-3",
                    published_at=datetime(2024, 1, 4),
                    remote_host="host-b",
                    remote_path="/four",
                    registry_type="npm",
                    ecosystem="npm",
                    package="pkg-four",
                    source="fixture",
                    observed_at=datetime(2024, 1, 4),
                ),
                McpRegistryEvent(
                    id=5,
                    registry_name="registry-b",
                    version="2.0.1",
                    server_id="server-4",
                    published_at=datetime(2024, 1, 5),
                    remote_host=None,
                    remote_path="/five",
                    registry_type="npm",
                    ecosystem="npm",
                    package="pkg-five",
                    source="fixture",
                    observed_at=datetime(2024, 1, 5),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry-events/remote-host-cardinality")
    def cardinality(db: Session = Depends(get_session)):
        return remote_host_cardinality(db)

    test_app.dependency_overrides[get_session] = lambda: SessionLocal()
    from fastapi.testclient import TestClient

    response = TestClient(test_app).get(
        "/api/registry-events/remote-host-cardinality"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 5
    assert payload["distinct_remote_hosts"] == 2
    assert payload["events_missing_remote_host"] == 1
    assert payload["top_remote_hosts"][0]["count"] >= payload["top_remote_hosts"][1]["count"]
    print("PASS")
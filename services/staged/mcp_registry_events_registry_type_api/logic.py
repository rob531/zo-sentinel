"""Logic for registry event registry-type mix reporting."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpRegistryEvent


def get_registry_type_mix(db: Session = Depends(get_session)) -> Dict[str, object]:
    """Return event counts and provenance coverage grouped by registry type."""
    rows = db.execute(
        select(
            McpRegistryEvent.registry_type,
            McpRegistryEvent.server_id,
            McpRegistryEvent.package,
            McpRegistryEvent.remote_host,
        )
    ).all()

    grouped: Dict[str, Dict[str, object]] = {}

    for registry_type, server_id, package, remote_host in rows:
        key = str(registry_type) if registry_type not in (None, "") else "unknown"
        if key not in grouped:
            grouped[key] = {
                "registry_type": key,
                "events": 0,
                "distinct_servers": set(),
                "missing_package": 0,
                "missing_remote_host": 0,
            }

        entry = grouped[key]
        entry["events"] = int(entry["events"]) + 1
        if server_id not in (None, ""):
            entry["distinct_servers"].add(server_id)
        if package in (None, "") or str(package).strip() == "":
            entry["missing_package"] = int(entry["missing_package"]) + 1
        if remote_host in (None, "") or str(remote_host).strip() == "":
            entry["missing_remote_host"] = int(entry["missing_remote_host"]) + 1

    by_registry_type: List[Dict[str, object]] = []
    for entry in grouped.values():
        by_registry_type.append(
            {
                "registry_type": entry["registry_type"],
                "events": int(entry["events"]),
                "distinct_servers": len(entry["distinct_servers"]),
                "missing_package": int(entry["missing_package"]),
                "missing_remote_host": int(entry["missing_remote_host"]),
            }
        )

    by_registry_type.sort(key=lambda item: (-int(item["events"]), str(item["registry_type"])))

    return {
        "total_events": sum(int(item["events"]) for item in by_registry_type),
        "by_registry_type": by_registry_type,
    }


registry_type_mix = get_registry_type_mix
get_registry_events_registry_type_mix = get_registry_type_mix


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)

    session_factory = Session(engine)
    with session_factory as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-a",
                    version="1.0.0",
                    server_id="server-a",
                    published_at=None,
                    remote_host="registry.example",
                    remote_path="/npm",
                    registry_type="npm",
                    ecosystem="npm",
                    package="package-a",
                    source="test",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-a",
                    version="1.0.1",
                    server_id="server-a",
                    published_at=None,
                    remote_host="registry.example",
                    remote_path="/npm",
                    registry_type="npm",
                    ecosystem="npm",
                    package=None,
                    source="test",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-b",
                    version="2.0.0",
                    server_id="server-b",
                    published_at=None,
                    remote_host="registry.example",
                    remote_path="/pypi",
                    registry_type="pypi",
                    ecosystem="pypi",
                    package="package-b",
                    source="test",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="registry-b",
                    version="2.0.1",
                    server_id="server-c",
                    published_at=None,
                    remote_host=None,
                    remote_path="/pypi",
                    registry_type="pypi",
                    ecosystem="pypi",
                    package="package-c",
                    source="test",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/events/registry-type-mix")
    def registry_type_mix_endpoint(db: Session = Depends(get_session)):
        return get_registry_type_mix(db)

    def override_get_session():
        with session_factory as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/registry/events/registry-type-mix")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["by_registry_type"]) == 2
    npm_entry = next(
        item for item in payload["by_registry_type"] if item["registry_type"] == "npm"
    )
    assert npm_entry["missing_package"] == 1
    print("PASS")
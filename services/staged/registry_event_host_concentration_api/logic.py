"""logic.py -- host concentration computation for registry events."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def fetch_host_concentration_rows(db: Session) -> List[Dict[str, Any]]:
    """Load registry event fields from the real application database."""
    result = db.execute(
        select(
            McpRegistryEvent.server_id,
            McpRegistryEvent.remote_host,
            McpRegistryEvent.remote_path,
            McpRegistryEvent.registry_name,
            McpRegistryEvent.registry_type,
            McpRegistryEvent.ecosystem,
            McpRegistryEvent.published_at,
            McpRegistryEvent.observed_at,
        )
    ).mappings()
    return [dict(row) for row in result.all()]


def compute_host_concentration(rows: list[dict], top_n: int = 20) -> dict:
    """Summarize event and server concentration by remote host."""
    grouped: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "event_count": 0,
            "servers": set(),
            "ecosystems": set(),
            "registry_types": set(),
        }
    )

    for row in rows:
        remote_host = row.get("remote_host")
        host = "unknown" if remote_host is None else str(remote_host)
        item = grouped[host]
        item["event_count"] += 1

        server_id = row.get("server_id")
        if server_id is not None and str(server_id) != "":
            item["servers"].add(str(server_id))

        ecosystem = row.get("ecosystem")
        if ecosystem is not None and str(ecosystem) != "":
            item["ecosystems"].add(str(ecosystem))

        registry_type = row.get("registry_type")
        if registry_type is not None and str(registry_type) != "":
            item["registry_types"].add(str(registry_type))

    hosts = [
        {
            "remote_host": host,
            "event_count": int(values["event_count"]),
            "distinct_server_count": len(values["servers"]),
            "ecosystems": sorted(values["ecosystems"]),
            "registry_types": sorted(values["registry_types"]),
        }
        for host, values in grouped.items()
    ]
    hosts.sort(key=lambda item: (-item["event_count"], item["remote_host"]))

    total_events = sum(item["event_count"] for item in hosts)
    top_host_share = (
        float(hosts[0]["event_count"] / total_events)
        if hosts and total_events
        else 0.0
    )

    limit = max(0, int(top_n))
    return {
        "hosts": hosts[:limit],
        "total_hosts": len(hosts),
        "top_host_share": top_host_share,
    }


def load_host_concentration(db: Session, top_n: int = 20) -> dict:
    """Fetch real registry events and compute their host concentration."""
    return compute_host_concentration(fetch_host_concentration_rows(db), top_n)


def _self_test() -> None:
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

    with SessionLocal() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    server_id="server-a",
                    remote_host="host-a",
                    registry_name="registry-a",
                    ecosystem="python",
                    registry_type="pypi",
                ),
                McpRegistryEvent(
                    id=2,
                    server_id="server-b",
                    remote_host="host-a",
                    registry_name="registry-b",
                    ecosystem="python",
                    registry_type="pypi",
                ),
                McpRegistryEvent(
                    id=3,
                    server_id="server-c",
                    remote_host="host-b",
                    registry_name="registry-c",
                    ecosystem="npm",
                    registry_type="npm",
                ),
                McpRegistryEvent(
                    id=4,
                    server_id="server-d",
                    remote_host="host-c",
                    registry_name="registry-d",
                    ecosystem="npm",
                    registry_type="npm",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/events/host-concentration")
    def host_concentration(
        top_n: int = 20,
        db: Session = Depends(get_session),
    ) -> dict:
        result = load_host_concentration(db, top_n)
        result["computed_at"] = datetime.now(timezone.utc).isoformat()
        return result

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/events/host-concentration")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_hosts"] == 3
        host_a = next(
            host for host in payload["hosts"] if host["remote_host"] == "host-a"
        )
        assert host_a["event_count"] == 2
        assert host_a["distinct_server_count"] == 2
        assert payload["top_host_share"] == 0.5

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()
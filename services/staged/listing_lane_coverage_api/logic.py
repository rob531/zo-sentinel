"""logic.py -- listing lane coverage data and computation layer.

Reads the real application registry and listing history tables through the
application SQLAlchemy session. The optional self-test uses a local SQLite
session override only when this module is run directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpListingHistory, McpServerRegistry


def listing_lane_coverage(db: Session) -> Dict[str, Any]:
    """Return observation and live-registry coverage grouped by listing lane."""
    listing_rows = db.execute(
        select(McpListingHistory.lane, McpListingHistory.server_id)
    ).all()
    registry_servers = {
        server_id
        for (server_id,) in db.execute(
            select(McpServerRegistry.server_id)
        ).all()
        if server_id is not None
    }

    lanes: Dict[str, Dict[str, Any]] = {}
    all_servers = set()

    for lane, server_id in listing_rows:
        lane_name = lane if lane is not None else "unknown"
        if lane_name not in lanes:
            lanes[lane_name] = {
                "lane": lane_name,
                "observation_count": 0,
                "servers": set(),
            }
        lanes[lane_name]["observation_count"] += 1
        if server_id is not None:
            lanes[lane_name]["servers"].add(server_id)
            all_servers.add(server_id)

    output_lanes: List[Dict[str, Any]] = []
    for lane_data in lanes.values():
        servers = lane_data.pop("servers")
        server_count = len(servers)
        registry_covered_servers = len(servers & registry_servers)
        output_lanes.append(
            {
                "lane": lane_data["lane"],
                "observation_count": lane_data["observation_count"],
                "server_count": server_count,
                "registry_covered_servers": registry_covered_servers,
                "coverage_ratio": (
                    registry_covered_servers / server_count if server_count else 0.0
                ),
            }
        )

    output_lanes.sort(key=lambda item: (-item["server_count"], item["lane"]))

    return {
        "total_observations": len(listing_rows),
        "distinct_servers": len(all_servers),
        "lanes": output_lanes,
    }


# Keep common function names available to thin routers and contract tests.
lane_coverage = listing_lane_coverage
compute_lane_coverage = listing_lane_coverage


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpListingHistory.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/listing/lane-coverage")
    def lane_coverage_endpoint(db: Session = Depends(get_session)):
        return listing_lane_coverage(db)

    session = session_factory()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Server One",
                    registry_source="registry-a",
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Server Two",
                    registry_source="registry-a",
                ),
                McpServerRegistry(
                    server_id="server-4",
                    name="Server Four",
                    registry_source="registry-a",
                ),
                McpListingHistory(
                    id=1,
                    server_id="server-1",
                    listing_sha256="hash-1",
                    name="Server One",
                    registry_source="registry-a",
                    url="https://example.test/1",
                    description="First listing",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-2",
                    listing_sha256="hash-2",
                    name="Server Two",
                    registry_source="registry-a",
                    url="https://example.test/2",
                    description="Second listing",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-3",
                    listing_sha256="hash-3",
                    name="Server Three",
                    registry_source="registry-a",
                    url="https://example.test/3",
                    description="Third listing",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-1",
                    listing_sha256="hash-4",
                    name="Server One",
                    registry_source="registry-a",
                    url="https://example.test/4",
                    description="Fourth listing",
                    changed_fields="name",
                    lane="beta",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    with TestClient(local_app) as client:
        response = client.get("/api/listing/lane-coverage")

    assert response.status_code == 200
    payload = response.json()
    assert payload["distinct_servers"] == 3
    assert payload["total_observations"] == 4

    alpha = next(lane for lane in payload["lanes"] if lane["lane"] == "alpha")
    assert alpha["observation_count"] == 3
    assert alpha["server_count"] == 3
    assert alpha["registry_covered_servers"] == 2
    assert alpha["coverage_ratio"] == 2 / 3

    print("PASS")


if __name__ == "__main__":
    _self_test()
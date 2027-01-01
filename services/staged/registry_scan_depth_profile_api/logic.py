"""Data and computation layer for registry scan-depth profiling."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


TOP_SCANNED_LIMIT = 10
SCAN_COUNT_BUCKETS = ("0", "1", "2-5", "6-20", "21+")


def _scan_bucket(scan_count: Optional[int]) -> str:
    value = scan_count or 0
    if value <= 0:
        return "0"
    if value == 1:
        return "1"
    if value <= 5:
        return "2-5"
    if value <= 20:
        return "6-20"
    return "21+"


def get_scan_depth_profile(db: Session) -> Dict[str, Any]:
    """Build the registry scan-depth profile from the real registry table."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.scan_count,
            McpServerRegistry.risk_tier,
        )
    ).all()

    source_counts: Dict[str, int] = {}
    histogram: Dict[str, int] = {bucket: 0 for bucket in SCAN_COUNT_BUCKETS}
    top_scanned: List[Dict[str, Any]] = []
    never_tiered_count = 0
    max_scan_count = 0
    distinct_sources = set()

    for row in rows:
        source = row.registry_source
        if source is not None:
            distinct_sources.add(source)
            source_counts[source] = source_counts.get(source, 0) + 1

        scan_count = row.scan_count or 0
        histogram[_scan_bucket(scan_count)] += 1
        max_scan_count = max(max_scan_count, scan_count)

        if row.risk_tier is None:
            never_tiered_count += 1

        top_scanned.append(
            {
                "server_id": row.server_id,
                "name": row.name,
                "scan_count": scan_count,
                "risk_tier": row.risk_tier,
            }
        )

    top_scanned.sort(key=lambda item: (-item["scan_count"], item["server_id"] or ""))
    top_scanned = top_scanned[:TOP_SCANNED_LIMIT]

    by_registry_source = [
        {"registry_source": source, "servers": count}
        for source, count in sorted(source_counts.items(), key=lambda item: item[0])
    ]

    return {
        "total_servers": len(rows),
        "distinct_sources": len(distinct_sources),
        "by_registry_source": by_registry_source,
        "scan_count_histogram": [
            {"bucket": bucket, "servers": histogram[bucket]}
            for bucket in SCAN_COUNT_BUCKETS
        ],
        "max_scan_count": max_scan_count,
        "top_scanned": top_scanned,
        "never_tiered_count": never_tiered_count,
    }


def scan_depth_profile(db: Session) -> Dict[str, Any]:
    return get_scan_depth_profile(db)


def build_scan_depth_profile(db: Session) -> Dict[str, Any]:
    return get_scan_depth_profile(db)


def get_registry_scan_depth_profile(db: Session) -> Dict[str, Any]:
    return get_scan_depth_profile(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    SessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-0",
                    name="Server 0",
                    registry_source="registry-a",
                    scan_count=0,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="server-1",
                    name="Server 1",
                    registry_source="registry-a",
                    scan_count=1,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Server 2",
                    registry_source="registry-b",
                    scan_count=3,
                    risk_tier=None,
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Server 3",
                    registry_source="registry-b",
                    scan_count=25,
                    risk_tier="high",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/registry/scan-depth-profile")
    def scan_depth_profile_endpoint(db: Session = Depends(get_session)):
        return get_scan_depth_profile(db)

    response = TestClient(test_app).get("/api/registry/scan-depth-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert payload["distinct_sources"] == 2
    assert sum(item["servers"] for item in payload["scan_count_histogram"]) == 4
    assert payload["max_scan_count"] == 25
    assert payload["never_tiered_count"] == 1
    print("PASS")
"""Logic for the registry scan-count profile API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def _as_utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_scan_profile(db: Session) -> Dict[str, Any]:
    """Build scan profiles grouped by registry source from the app registry."""
    rows = db.execute(select(McpServerRegistry)).scalars().all()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=30)

    profiles: Dict[str, Dict[str, Any]] = {}
    total_servers = 0

    for row in rows:
        source = row.registry_source or "unknown"
        profile = profiles.setdefault(
            source,
            {
                "registry_source": source,
                "servers": 0,
                "never_scanned": 0,
                "avg_scan_count": 0.0,
                "scanned_once": 0,
                "scanned_3plus": 0,
                "stale_30d": 0,
                "risk_tiers": {},
                "_scan_sum": 0,
            },
        )

        scan_count = row.scan_count
        profile["servers"] += 1
        total_servers += 1

        if scan_count is None or scan_count == 0:
            profile["never_scanned"] += 1
        else:
            profile["_scan_sum"] += int(scan_count)
            if scan_count == 1:
                profile["scanned_once"] += 1
            if scan_count >= 3:
                profile["scanned_3plus"] += 1

        tier = row.risk_tier or "unknown"
        profile["risk_tiers"][tier] = profile["risk_tiers"].get(tier, 0) + 1

        last_seen = _as_utc(row.last_seen)
        if last_seen is not None and last_seen < cutoff:
            profile["stale_30d"] += 1

    sources: List[Dict[str, Any]] = []
    for source in sorted(profiles):
        profile = profiles[source]
        servers = profile["servers"]
        profile["avg_scan_count"] = (
            float(profile["_scan_sum"]) / servers if servers else 0.0
        )
        del profile["_scan_sum"]
        sources.append(profile)

    return {"sources": sources, "total_servers": total_servers}


def build_scan_profile(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use the build-style API."""
    return get_scan_profile(db)


def registry_scan_profile(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use the resource-style API."""
    return get_scan_profile(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def test_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = test_get_session

    @test_app.get("/api/registry/scan-profile")
    def scan_profile_endpoint(db: Session = Depends(get_session)):
        return get_scan_profile(db)

    session = TestSession()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="profile-test-1",
                    registry_source="source-a",
                    scan_count=0,
                    risk_tier="high",
                    last_seen=datetime.now(timezone.utc) - timedelta(days=40),
                ),
                McpServerRegistry(
                    server_id="profile-test-2",
                    registry_source="source-a",
                    scan_count=1,
                    risk_tier="low",
                    last_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="profile-test-3",
                    registry_source="source-b",
                    scan_count=2,
                    risk_tier="medium",
                    last_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="profile-test-4",
                    registry_source="source-b",
                    scan_count=4,
                    risk_tier="high",
                    last_seen=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/scan-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 4
        source_a = next(
            source for source in payload["sources"] if source["registry_source"] == "source-a"
        )
        assert source_a["never_scanned"] == 1
        assert source_a["stale_30d"] == 1

    print("PASS")
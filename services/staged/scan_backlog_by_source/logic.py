"""logic.py -- scan backlog computation over the real server registry."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def scan_backlog_by_source(db: Session, days: int) -> Dict:
    """Return servers that have never been scanned or are older than ``days``."""
    if days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")

    cutoff = datetime.now().replace(microsecond=0) - timedelta(days=days)
    servers = (
        db.execute(
            select(McpServerRegistry).where(
                or_(
                    McpServerRegistry.last_scanned.is_(None),
                    McpServerRegistry.last_scanned < cutoff,
                )
            )
        )
        .scalars()
        .all()
    )

    source_counts: Dict[str, Dict] = {}
    tier_counts: Dict[str, int] = {}

    for server in servers:
        source = server.registry_source or "unknown"
        tier = server.risk_tier or "unknown"

        source_data = source_counts.setdefault(
            source,
            {
                "registry_source": source,
                "backlog_count": 0,
                "oldest_last_scan": None,
                "never_scanned_count": 0,
            },
        )
        source_data["backlog_count"] += 1
        tier_counts[tier] = tier_counts.get(tier, 0) + 1

        if server.last_scanned is None:
            source_data["never_scanned_count"] += 1
        else:
            oldest = source_data["oldest_last_scan"]
            if oldest is None or server.last_scanned < oldest:
                source_data["oldest_last_scan"] = server.last_scanned

    by_source: List[Dict] = []
    for source in sorted(source_counts):
        item = source_counts[source]
        oldest = item["oldest_last_scan"]
        item["oldest_last_scan"] = oldest.isoformat() if oldest is not None else None
        by_source.append(item)

    return {
        "days": days,
        "backlog_total": len(servers),
        "by_source": by_source,
        "by_tier": {tier: tier_counts[tier] for tier in sorted(tier_counts)},
    }


def get_scan_backlog(db: Session, days: int) -> Dict:
    """Compatibility alias for callers using the service operation name."""
    return scan_backlog_by_source(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    McpServerRegistry.__table__.create(engine)

    now = datetime.now().replace(microsecond=0)
    with TestingSessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="scan-test-never",
                    name="Never scanned",
                    url="https://never.example",
                    registry_source="github",
                    risk_tier="high",
                    last_scanned=None,
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="scan-test-stale",
                    name="Stale",
                    url="https://stale.example",
                    registry_source="github",
                    risk_tier="medium",
                    last_scanned=now - timedelta(days=31),
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="scan-test-fresh-one",
                    name="Fresh one",
                    url="https://fresh-one.example",
                    registry_source="npm",
                    risk_tier="low",
                    last_scanned=now - timedelta(days=1),
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="scan-test-fresh-two",
                    name="Fresh two",
                    url="https://fresh-two.example",
                    registry_source="npm",
                    risk_tier="low",
                    last_scanned=now - timedelta(days=2),
                    last_seen=now,
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()

        @test_app.get("/api/registry/scan-backlog")
        def scan_backlog_endpoint(
            days: int = Query(30, ge=1, le=365),
            db: Session = Depends(get_session),
        ):
            return scan_backlog_by_source(db, days)

        def override_session():
            yield db

        test_app.dependency_overrides[get_session] = override_session
        response = TestClient(test_app).get(
            "/api/registry/scan-backlog", params={"days": 30}
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["backlog_total"] == 2
        assert payload["by_source"][0]["never_scanned_count"] == 1
        print("PASS")
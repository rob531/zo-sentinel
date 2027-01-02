"""logic.py -- registry scan coverage and rescan backlog computation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

from sqlalchemy import asc, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def get_scan_coverage(db: Session, stale_hours: int) -> Dict[str, object]:
    """Return the registry rescan backlog for the supplied staleness window."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        hours=int(stale_hours)
    )

    total_servers = int(
        db.execute(select(func.count()).select_from(McpServerRegistry)).scalar_one()
    )
    never_scanned = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(McpServerRegistry.scan_count == 0)
        ).scalar_one()
    )
    stale_count = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(
                McpServerRegistry.last_scanned.is_not(None),
                McpServerRegistry.last_scanned < cutoff,
            )
        ).scalar_one()
    )
    null_last_scanned = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(McpServerRegistry.last_scanned.is_(None))
        ).scalar_one()
    )

    never_scanned_servers = [
        str(server_id)
        for server_id in db.execute(
            select(McpServerRegistry.server_id)
            .where(McpServerRegistry.scan_count == 0)
            .order_by(
                asc(McpServerRegistry.first_seen),
                asc(McpServerRegistry.server_id),
            )
            .limit(20)
        ).scalars()
    ]

    return {
        "stale_hours": int(stale_hours),
        "never_scanned": never_scanned,
        "never_scanned_servers": never_scanned_servers,
        "stale_count": stale_count,
        "null_last_scanned": null_last_scanned,
        "total_servers": total_servers,
    }


compute_scan_coverage = get_scan_coverage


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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with TestSession() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="never-scanned",
                    scan_count=0,
                    first_seen=now - timedelta(days=2),
                    last_scanned=None,
                ),
                McpServerRegistry(
                    server_id="stale",
                    scan_count=1,
                    first_seen=now - timedelta(days=3),
                    last_scanned=now - timedelta(hours=48),
                ),
                McpServerRegistry(
                    server_id="null-last-scanned",
                    scan_count=1,
                    first_seen=now - timedelta(days=1),
                    last_scanned=None,
                ),
                McpServerRegistry(
                    server_id="fresh",
                    scan_count=1,
                    first_seen=now - timedelta(days=1),
                    last_scanned=now - timedelta(hours=1),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/scan-coverage")
    def scan_coverage(stale_hours: int = 24, db: Session = Depends(get_session)):
        return get_scan_coverage(db, stale_hours)

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/scan-coverage?stale_hours=24")
        assert response.status_code == 200
        payload = response.json()
        assert payload["never_scanned"] == 1
        assert payload["stale_count"] == 1
        assert payload["total_servers"] == 4
        assert payload["never_scanned_servers"] == ["never-scanned"]

    print("PASS")
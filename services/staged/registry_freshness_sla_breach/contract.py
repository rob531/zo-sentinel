"""Acceptance self-test for the registry freshness SLA breach service."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, FreshnessStat, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="fresh",
                name="Fresh",
                registry_source="registry-a",
                risk_tier="LOW",
                trust_score=0.95,
                last_seen=now,
                last_scanned=now,
                scan_count=2,
                first_seen=now - timedelta(days=2),
            ),
            McpServerRegistry(
                server_id="stale-scanned",
                name="Stale Scanned",
                registry_source="registry-a",
                risk_tier="HIGH",
                trust_score=0.40,
                last_seen=now,
                last_scanned=now - timedelta(hours=48),
                scan_count=1,
                first_seen=now - timedelta(days=5),
            ),
            McpServerRegistry(
                server_id="stale-seen",
                name="Stale Seen",
                registry_source="registry-b",
                risk_tier="MEDIUM",
                trust_score=0.65,
                last_seen=now - timedelta(hours=36),
                last_scanned=now,
                scan_count=1,
                first_seen=now - timedelta(days=3),
            ),
            McpServerRegistry(
                server_id="never-scanned",
                name="Never Scanned",
                registry_source="registry-b",
                risk_tier="HIGH",
                trust_score=0.25,
                last_seen=now,
                last_scanned=None,
                scan_count=0,
                first_seen=now - timedelta(days=1),
            ),
            FreshnessStat(
                surface="registry",
                payload={"checked": True},
                computed_at=now,
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/freshness/sla-breaches", params={"hours": 24, "limit": 50})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scan_stale_count"] == 1, body
    assert body["never_scanned_count"] == 1, body
    assert any(
        offender["server_id"] == "stale-scanned"
        for offender in body["worst_offenders"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
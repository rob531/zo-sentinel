"""Acceptance self-test for the server_seen_window_api service."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    s = TestingSession()
    s.add(
        McpServerRegistry(
            server_id="seen-0d",
            name="Seen 0d",
            last_seen=now - timedelta(hours=1),
            last_scanned=now - timedelta(hours=1),
            risk_tier="LOW",
            verdict="PASS",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="seen-3d",
            name="Seen 3d",
            last_seen=now - timedelta(days=3),
            last_scanned=now - timedelta(days=3),
            risk_tier="MEDIUM",
            verdict="WARN",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="seen-40d",
            name="Seen 40d",
            last_seen=now - timedelta(days=40),
            last_scanned=now - timedelta(days=40),
            risk_tier="HIGH",
            verdict="FAIL",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="never-seen",
            name="Never seen",
            last_seen=None,
            last_scanned=None,
            risk_tier="LOW",
            verdict="UNKNOWN",
        )
    )
    s.commit()
    s.close()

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
    response = client.get("/api/servers/seen-window", params={"days": 90})
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 90, body
    assert body["total_servers"] == 4, body
    assert body["never_scanned"] == 1, body

    buckets = {item["bucket"]: item for item in body["buckets"]}
    assert buckets["0-1d"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
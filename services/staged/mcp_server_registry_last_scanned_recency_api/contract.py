"""Acceptance self-test for the MCP server registry last-scanned recency API."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-recency-1",
                name="Recent server",
                last_scanned=now - timedelta(hours=2),
                scan_count=1,
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-recency-2",
                name="Three-day server",
                last_scanned=now - timedelta(days=3),
                scan_count=1,
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-recency-3",
                name="Forty-day server",
                last_scanned=now - timedelta(days=40),
                scan_count=1,
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-recency-4",
                name="Two-hundred-day server",
                last_scanned=now - timedelta(days=200),
                scan_count=1,
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-recency-5",
                name="Never-scanned server one",
                last_scanned=None,
                scan_count=0,
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-recency-6",
                name="Never-scanned server two",
                last_scanned=None,
                scan_count=0,
                registry_source="test",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry/last-scanned-recency")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 6, body
    assert body["scanned"] == 4, body
    assert body["never_scanned"] == 2, body
    buckets = {item["bucket"]: item["count"] for item in body["buckets"]}
    assert buckets["never"] == 2, body
    assert buckets[">90d"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)
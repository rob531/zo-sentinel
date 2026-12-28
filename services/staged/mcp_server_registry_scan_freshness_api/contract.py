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
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now()
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="never-scanned",
                name="Never scanned",
                registry_source="test",
                url="https://example.invalid/never",
                trust_score=0.5,
                verdict="unknown",
                confidence=0.5,
                last_assessed=now,
                last_scanned=None,
                last_seen=now,
                scan_count=0,
                risk_tier=None,
            ),
            McpServerRegistry(
                server_id="scanned-today-1",
                name="Scanned today 1",
                registry_source="test",
                url="https://example.invalid/today-1",
                trust_score=0.8,
                verdict="trusted",
                confidence=0.9,
                last_assessed=now,
                last_scanned=now - timedelta(hours=2),
                last_seen=now,
                scan_count=1,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="scanned-today-2",
                name="Scanned today 2",
                registry_source="test",
                url="https://example.invalid/today-2",
                trust_score=0.7,
                verdict="trusted",
                confidence=0.8,
                last_assessed=now,
                last_scanned=now - timedelta(hours=12),
                last_seen=now,
                scan_count=1,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="scanned-10-days",
                name="Scanned 10 days ago",
                registry_source="test",
                url="https://example.invalid/ten-days",
                trust_score=0.6,
                verdict="review",
                confidence=0.7,
                last_assessed=now,
                last_scanned=now - timedelta(days=10),
                last_seen=now,
                scan_count=1,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="scanned-40-days",
                name="Scanned 40 days ago",
                registry_source="test",
                url="https://example.invalid/forty-days",
                trust_score=0.4,
                verdict="unknown",
                confidence=0.5,
                last_assessed=now,
                last_scanned=now - timedelta(days=40),
                last_seen=now,
                scan_count=1,
                risk_tier="LOW",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get(
        "/api/registry/scan-freshness",
        params={"now": now.isoformat()},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 5, body
    assert body["never_scanned"] == 1, body
    assert body["scanned_24h"] == 2, body
    assert any(
        item.get("risk_tier") is None and item.get("never_scanned") == 1
        for item in body["by_tier"]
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
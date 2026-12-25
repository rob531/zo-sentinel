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

    now = datetime(2024, 1, 15, 12, 0, 0)
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-same-day-1",
                name="Same Day One",
                first_seen=now,
                last_seen=now,
                last_scanned=None,
                scan_count=3,
                verdict="safe",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-same-day-2",
                name="Same Day Two",
                first_seen=now,
                last_seen=now,
                last_scanned=now,
                scan_count=4,
                verdict=None,
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-one-week",
                name="One Week",
                first_seen=now - timedelta(days=3),
                last_seen=now,
                last_scanned=now,
                scan_count=5,
                verdict="safe",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="srv-one-month",
                name="One Month",
                first_seen=now - timedelta(days=15),
                last_seen=now,
                last_scanned=now,
                scan_count=6,
                verdict="safe",
                registry_source="test",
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

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = _override

    client = TestClient(that_app)
    response = client.get("/api/registry/observation-age-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body
    assert body["bands"][0]["servers"] == 2, body
    assert body["bands"][0]["never_scanned"] == 1, body
    assert body["bands"][0]["no_verdict"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
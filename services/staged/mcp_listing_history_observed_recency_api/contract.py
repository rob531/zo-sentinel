"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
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
    from app.models import Base, McpListingHistory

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
        McpListingHistory(
            server_id="observed-server-1",
            listing_sha256="observed-sha-1",
            name="Observed Server 1",
            registry_source="registry-a",
            lane="lane-a",
            observed_at=now,
        )
    )
    s.add(
        McpListingHistory(
            server_id="observed-server-2",
            listing_sha256="observed-sha-2",
            name="Observed Server 2",
            registry_source="registry-a",
            lane="lane-b",
            observed_at=now - timedelta(days=2),
        )
    )
    s.add(
        McpListingHistory(
            server_id="observed-server-3",
            listing_sha256="observed-sha-3",
            name="Observed Server 3",
            registry_source="registry-a",
            lane="lane-a",
            observed_at=now - timedelta(days=20),
        )
    )
    s.add(
        McpListingHistory(
            server_id="observed-server-4",
            listing_sha256="observed-sha-4",
            name="Observed Server 4",
            registry_source="registry-a",
            lane="lane-b",
            observed_at=now - timedelta(days=200),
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
    response = client.get("/api/listing/observed-recency")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    buckets = body["buckets"]
    assert len(buckets) == 5, body

    by_window = {bucket["window"]: bucket for bucket in buckets}
    assert by_window["0-1d"]["count"] == 1, body
    assert by_window["90d+"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loud, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for listing_history_name_change_rate_api."""
from __future__ import annotations

import sys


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

    s = TestingSession()
    s.add_all(
        [
            McpListingHistory(
                server_id="srv-renamed",
                listing_sha256="renamed-1",
                name="Original",
                lane="core",
            ),
            McpListingHistory(
                server_id="srv-renamed",
                listing_sha256="renamed-2",
                name="Renamed",
                lane="core",
            ),
            McpListingHistory(
                server_id="srv-renamed",
                listing_sha256="renamed-3",
                name="Renamed",
                lane="core",
            ),
            McpListingHistory(
                server_id="srv-stable",
                listing_sha256="stable-1",
                name="Stable",
                lane="core",
            ),
            McpListingHistory(
                server_id="srv-stable",
                listing_sha256="stable-2",
                name="Stable",
                lane="core",
            ),
            McpListingHistory(
                server_id="srv-stable",
                listing_sha256="stable-3",
                name="Stable",
                lane="core",
            ),
        ]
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
    response = client.get("/api/listing-history/name-change-rate?days=30")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name_changed_servers"] == 1, body
    assert abs(body["name_change_rate"] - 0.5) <= 1e-6, body
    assert body["lanes"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
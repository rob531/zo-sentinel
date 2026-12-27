from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpListingHistory

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    observed_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="srv1",
                listing_sha256="sha-1",
                name="Alpha 1",
                registry_source="registry-a",
                url="https://example.test/alpha-1",
                description=None,
                changed_fields="name",
                lane="alpha",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=2,
                server_id="srv1",
                listing_sha256="sha-2",
                name="Alpha 2",
                registry_source="registry-a",
                url="https://example.test/alpha-2",
                description=None,
                changed_fields="url",
                lane="alpha",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=3,
                server_id="srv2",
                listing_sha256="sha-3",
                name="Alpha 3",
                registry_source="registry-b",
                url="https://example.test/alpha-3",
                description=None,
                changed_fields=None,
                lane="alpha",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=4,
                server_id="srv3",
                listing_sha256="sha-4",
                name="Beta 1",
                registry_source="registry-a",
                url="https://example.test/beta-1",
                description=None,
                changed_fields="name",
                lane="beta",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=5,
                server_id="srv4",
                listing_sha256="sha-5",
                name="Beta 2",
                registry_source="registry-c",
                url="https://example.test/beta-2",
                description=None,
                changed_fields="",
                lane="beta",
                observed_at=observed_at,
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
    response = client.get("/api/registry/listing-history/lane-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["lanes_count"] == 2, body
    assert body["total_listings"] == 5, body

    alpha = next(lane for lane in body["lanes"] if lane["lane"] == "alpha")
    assert alpha["listing_count"] == 3, body
    assert alpha["distinct_servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
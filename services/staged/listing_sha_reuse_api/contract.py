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
    s.add(
        McpListingHistory(
            server_id="srv1",
            listing_sha256="shared-sha",
            name="Shared listing",
            registry_source="registry-a",
            url="https://example.test/shared",
            lane="stable",
            observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv2",
            listing_sha256="shared-sha",
            name="Shared listing",
            registry_source="registry-b",
            url="https://example.test/shared",
            lane="stable",
            observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv3",
            listing_sha256="unique-sha",
            name="Unique listing",
            registry_source="registry-c",
            url="https://example.test/unique",
            lane="experimental",
            observed_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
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
    response = client.get("/api/registry/listing-sha-reuse")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["collision_count"] == 1, body
    assert body["rows_involved"] == 2, body
    assert len(body["collisions"]) == 1, body
    collision = body["collisions"][0]
    assert collision["listing_sha256"] == "shared-sha", body
    assert collision["server_ids"] == ["srv1", "srv2"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
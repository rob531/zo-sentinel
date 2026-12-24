"""Acceptance self-test for the listing history change event rate service."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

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
                server_id="srv1",
                name="A",
                registry_source="test",
                url="https://example.test/a",
                description="first",
                changed_fields="description,url",
                lane="alpha",
                observed_at=datetime(2025, 1, 1, 12, 0, 0),
                listing_sha256="sha-a-1",
            ),
            McpListingHistory(
                server_id="srv1",
                name="A",
                registry_source="test",
                url="https://example.test/a",
                description="second",
                changed_fields=None,
                lane="alpha",
                observed_at=datetime(2025, 1, 2, 12, 0, 0),
                listing_sha256="sha-a-2",
            ),
            McpListingHistory(
                server_id="srv2",
                name="B",
                registry_source="test",
                url="https://example.test/b",
                description="first",
                changed_fields="description",
                lane="beta",
                observed_at=datetime(2025, 1, 1, 13, 0, 0),
                listing_sha256="sha-b-1",
            ),
            McpListingHistory(
                server_id="srv2",
                name="B",
                registry_source="test",
                url="https://example.test/b",
                description="second",
                changed_fields=None,
                lane="beta",
                observed_at=datetime(2025, 1, 2, 13, 0, 0),
                listing_sha256="sha-b-2",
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
    response = client.get("/api/registry/listing-change-rate")
    assert response.status_code == 200, response.text
    body = response.json()

    assert len(body["daily"]) == 2, body
    daily = {item["date"]: item for item in body["daily"]}
    assert daily["2025-01-01"]["events"] == 2, body

    lanes = {item["lane"] for item in body["by_lane"]}
    assert "alpha" in lanes, body
    assert "beta" in lanes, body
    assert body["totals"]["servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
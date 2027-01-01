"""Acceptance self-test for listing_history_server_change_depth_api."""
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

    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="srv-low",
                lane="stable",
                changed_fields="alpha",
                listing_sha256="sha-low-1",
            ),
            McpListingHistory(
                id=2,
                server_id="srv-medium",
                lane="stable",
                changed_fields="alpha,beta",
                listing_sha256="sha-medium-1",
            ),
            McpListingHistory(
                id=3,
                server_id="srv-medium",
                lane="stable",
                changed_fields="gamma",
                listing_sha256="sha-medium-2",
            ),
            McpListingHistory(
                id=4,
                server_id="srv-high",
                lane="stable",
                changed_fields="delta",
                listing_sha256="sha-high-1",
            ),
            McpListingHistory(
                id=5,
                server_id="srv-high",
                lane="stable",
                changed_fields="epsilon",
                listing_sha256="sha-high-2",
            ),
            McpListingHistory(
                id=6,
                server_id="srv-high",
                lane="stable",
                changed_fields="zeta",
                listing_sha256="sha-high-3",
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
    response = client.get("/api/listing-history/server-change-depth")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["servers"] == 3, body

    bucket_counts = {entry["bucket"]: entry["server_count"] for entry in body["buckets"]}
    assert bucket_counts["1"] == 1, body
    assert bucket_counts["2-3"] == 2, body
    assert bucket_counts["4-10"] == 0, body
    assert bucket_counts[">10"] == 0, body

    high = next(
        (entry for entry in body["top_servers"] if entry["server_id"] == "srv-high"),
        None,
    )
    assert high is not None, body
    assert high["revisions"] == 3, body
    assert high["changed_field_tokens"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
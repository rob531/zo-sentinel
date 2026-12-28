"""Acceptance self-test for the vuln advisory fetch-lag distribution service."""

from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import VulnAdvisory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            VulnAdvisory(
                id=1,
                feed="alpha",
                published_at=datetime(2025, 1, 1, 0, 0),
                fetched_at=datetime(2025, 1, 1, 0, 30),
                source_url="https://example.test/advisories/1",
            ),
            VulnAdvisory(
                id=2,
                feed="alpha",
                published_at=datetime(2025, 1, 2, 0, 0),
                fetched_at=datetime(2025, 1, 2, 5, 0),
                source_url="https://example.test/advisories/2",
            ),
            VulnAdvisory(
                id=3,
                feed="beta",
                published_at=datetime(2025, 1, 3, 0, 0),
                fetched_at=datetime(2025, 1, 5, 0, 0),
                source_url="https://example.test/advisories/3",
            ),
            VulnAdvisory(
                id=4,
                feed="beta",
                published_at=datetime(2025, 1, 4, 0, 0),
                fetched_at=datetime(2025, 1, 8, 0, 0),
                source_url="https://example.test/advisories/4",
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
    response = client.get("/api/vuln/fetch-lag")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["advisories"] == 4, body
    assert body["lag_hours"]["min"] == 0.5, body
    assert body["lag_hours"]["max"] == 96.0, body
    assert body["lag_hours"]["median"] == 26.5, body

    buckets = {entry["bucket"]: entry["count"] for entry in body["buckets"]}
    assert buckets == {
        "under_1h": 1,
        "1_to_6h": 1,
        "6_to_24h": 0,
        "1_to_3d": 1,
        "over_3d": 1,
    }, body

    by_feed = {entry["feed"]: entry for entry in body["by_feed"]}
    assert by_feed["alpha"]["advisories"] == 2, body
    assert by_feed["alpha"]["median_lag_hours"] == 2.75, body
    assert by_feed["alpha"]["max_lag_hours"] == 5.0, body
    assert by_feed["beta"]["advisories"] == 2, body
    assert by_feed["beta"]["median_lag_hours"] == 72.0, body
    assert by_feed["beta"]["max_lag_hours"] == 96.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for the listing observation cadence API."""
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
    from app.models import McpListingHistory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [
        McpListingHistory(
            server_id="srv-hourly",
            listing_sha256=f"hourly-{index}",
            observed_at=start + timedelta(hours=index),
        )
        for index in range(6)
    ]
    rows.extend(
        McpListingHistory(
            server_id="srv-twelve-hour",
            listing_sha256=f"twelve-hour-{index}",
            observed_at=start + timedelta(days=1, hours=12 * index),
        )
        for index in range(4)
    )
    rows.extend(
        McpListingHistory(
            server_id="srv-daily",
            listing_sha256=f"daily-{index}",
            observed_at=start + timedelta(days=3 + 2 * index),
        )
        for index in range(3)
    )
    rows.extend(
        McpListingHistory(
            server_id="srv-weekly",
            listing_sha256=f"weekly-{index}",
            observed_at=start + timedelta(days=6 + 10 * index),
        )
        for index in range(2)
    )

    session = testing_session()
    try:
        session.add_all(rows)
        session.commit()
    finally:
        session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    response = TestClient(app).get("/api/listing/observation-cadence")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["servers_observed"] == 4, body
    assert body["total_observations"] == len(rows), body
    assert body["by_cadence_band"], body

    most_observed = body["most_frequently_observed_servers"]
    assert most_observed, body
    assert most_observed[0]["server_id"] == "srv-hourly", body
    assert most_observed[0]["observations"] == 6, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)
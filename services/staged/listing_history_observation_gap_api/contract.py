"""Acceptance self-test for the listing history observation gap API."""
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
    from app.models import Base, McpListingHistory, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[McpServerRegistry.__table__, McpListingHistory.__table__],
    )
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    observed_at = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=48)

    session = testing_session()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="observed-server",
                    name="Observed Server",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="unobserved-server",
                    name="Unobserved Server",
                    risk_tier="LOW",
                ),
                McpListingHistory(
                    id=1,
                    server_id="observed-server",
                    listing_sha256="a" * 64,
                    name="Observed Server",
                    registry_source="test",
                    url="https://example.test/observed-server",
                    description="Listing observation used by the acceptance test.",
                    changed_fields="[]",
                    lane="default",
                    observed_at=observed_at,
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/registry/listing-observation-gap")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["days"] == 90, body
    assert body["bucket_hours"] == 24, body
    assert body["servers_within_window"] == 1, body
    assert body["servers_never_observed"] == 1, body
    assert body["buckets"], body
    assert sum(bucket["servers"] for bucket in body["buckets"]) == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for registry_event_published_recency_api."""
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
    from app.models import Base, McpRegistryEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    published_ages = [
        now - timedelta(hours=12),
        now - timedelta(hours=12),
        now - timedelta(days=3),
        now - timedelta(days=3),
        now - timedelta(days=10),
    ]

    session = TestingSession()
    try:
        for index, published_at in enumerate(published_ages, start=1):
            session.add(
                McpRegistryEvent(
                    id=index,
                    registry_name=f"registry-{index}",
                    version="1.0.0",
                    published_at=published_at,
                    observed_at=now,
                )
            )
        session.add(
            McpRegistryEvent(
                id=6,
                registry_name="registry-6",
                version="1.0.0",
                published_at=None,
                observed_at=now,
            )
        )
        session.commit()
    finally:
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
    response = client.get("/api/registry-events/published-recency?days=90")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 90, body
    assert body["total_events"] == 6, body
    assert body["unpublished"] == 1, body

    buckets = body["buckets"]
    assert len(buckets) == 5, body
    non_empty_buckets = [bucket for bucket in buckets if bucket["count"] > 0]
    assert len(non_empty_buckets) == 3, body
    assert sum(bucket["count"] for bucket in buckets) + body["unpublished"] == body["total_events"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)
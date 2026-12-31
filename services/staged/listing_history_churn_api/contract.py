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
    from app.models import Base, McpListingHistory

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        McpListingHistory(
            id=1,
            server_id="srv-churn",
            listing_sha256="sha-a",
            name="Churned Server",
            registry_source="registry",
            url="https://example.com/a",
            description="Initial listing",
            changed_fields="url",
            lane="primary",
            observed_at=now - timedelta(days=2),
        )
    )
    s.add(
        McpListingHistory(
            id=2,
            server_id="srv-churn",
            listing_sha256="sha-b",
            name="Churned Server",
            registry_source="registry",
            url="https://example.com/b",
            description="Updated listing",
            changed_fields=None,
            lane="primary",
            observed_at=now - timedelta(days=1),
        )
    )
    s.add(
        McpListingHistory(
            id=3,
            server_id="srv-stable",
            listing_sha256="sha-c",
            name="Stable Server",
            registry_source="registry",
            url="https://example.com/c",
            description=None,
            changed_fields=None,
            lane="secondary",
            observed_at=now - timedelta(days=3),
        )
    )
    s.add(
        McpListingHistory(
            id=4,
            server_id="srv-other",
            listing_sha256="sha-d",
            name="Other Server",
            registry_source="registry",
            url="https://example.com/d",
            description="Another listing",
            changed_fields="description",
            lane="primary",
            observed_at=now - timedelta(days=4),
        )
    )
    s.add(
        McpListingHistory(
            id=5,
            server_id="srv-other",
            listing_sha256="sha-e",
            name="Other Server",
            registry_source="registry",
            url="https://example.com/e",
            description=None,
            changed_fields=None,
            lane="primary",
            observed_at=now - timedelta(days=5),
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
    response = client.get("/api/listing/churn")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 90, body
    assert body["server_count"] == 3, body
    assert len(body["churn"]) == 3, body

    churned = next(item for item in body["churn"] if item["server_id"] == "srv-churn")
    assert churned["distinct_listings"] == 2, body
    assert "url" in churned["changed_fields"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
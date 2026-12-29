"""Acceptance self-test for the listing history change fields API."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    observed_at = datetime.now(timezone.utc) - timedelta(days=1)
    session = testing_session()
    session.add_all(
        [
            McpListingHistory(
                listing_sha256="sha-1",
                server_id="server-1",
                name="Listing One",
                registry_source="registry",
                url="https://example.test/one",
                description="First listing",
                changed_fields="name",
                lane="alpha",
                observed_at=observed_at,
            ),
            McpListingHistory(
                listing_sha256="sha-2",
                server_id="server-1",
                name="Listing Two",
                registry_source="registry",
                url="https://example.test/two",
                description="Second listing",
                changed_fields="name",
                lane="alpha",
                observed_at=observed_at,
            ),
            McpListingHistory(
                listing_sha256="sha-3",
                server_id="server-2",
                name="Listing Three",
                registry_source="registry",
                url="https://example.test/three",
                description="Third listing",
                changed_fields="description",
                lane="beta",
                observed_at=observed_at,
            ),
            McpListingHistory(
                listing_sha256="sha-4",
                server_id="server-2",
                name="Listing Four",
                registry_source="registry",
                url="https://example.test/four",
                description="Fourth listing",
                changed_fields="description",
                lane="beta",
                observed_at=observed_at,
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/registry/listing-change-fields")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 4, body
    by_field = {item["field"]: item["count"] for item in body["by_field"]}
    assert "name" in by_field or "description" in by_field, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
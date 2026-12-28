"""Acceptance self-test for the listing history lane distribution service."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="srv-1",
                listing_sha256="sha-1",
                name="Listing 1",
                registry_source="github",
                url="https://example.test/1",
                description="First listing",
                changed_fields="name",
                lane="alpha",
                observed_at=now,
            ),
            McpListingHistory(
                id=2,
                server_id="srv-2",
                listing_sha256="sha-2",
                name="Listing 2",
                registry_source="pypi",
                url="https://example.test/2",
                description="Second listing",
                changed_fields="lane",
                lane="alpha",
                observed_at=now,
            ),
            McpListingHistory(
                id=3,
                server_id="srv-3",
                listing_sha256="sha-3",
                name="Listing 3",
                registry_source="github",
                url="https://example.test/3",
                description="Third listing",
                changed_fields="url",
                lane="beta",
                observed_at=now,
            ),
            McpListingHistory(
                id=4,
                server_id="srv-4",
                listing_sha256="sha-4",
                name="Listing 4",
                registry_source="pypi",
                url="https://example.test/4",
                description="Fourth listing",
                changed_fields="name",
                lane=None,
                observed_at=now,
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
    response = client.get("/api/registry/listing-history/lanes")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 4, body

    lanes = {item["lane"]: item for item in body["lanes"]}
    sources = {item["registry_source"]: item for item in body["sources"]}

    assert "unknown" in lanes, body
    assert lanes["unknown"]["count"] == 1, body
    assert lanes["alpha"]["count"] == 2, body
    assert lanes["beta"]["count"] == 1, body
    assert sources["github"]["count"] == 2, body
    assert sources["pypi"]["count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
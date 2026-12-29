"""Acceptance self-test for the listing history changed-fields mix service."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                server_id="srv1",
                changed_fields="alpha,beta",
                lane="index",
                listing_sha256="sha-1",
                name="server one",
                registry_source="registry",
            ),
            McpListingHistory(
                server_id="srv1",
                changed_fields="alpha",
                lane="index",
                listing_sha256="sha-2",
                name="server one",
                registry_source="registry",
            ),
            McpListingHistory(
                server_id="srv2",
                changed_fields="beta",
                lane="index",
                listing_sha256="sha-3",
                name="server two",
                registry_source="registry",
            ),
            McpListingHistory(
                server_id="srv2",
                changed_fields="alpha,beta",
                lane="index",
                listing_sha256="sha-4",
                name="server two",
                registry_source="registry",
            ),
            McpListingHistory(
                server_id="srv3",
                changed_fields="alpha",
                lane="index",
                listing_sha256="sha-5",
                name="server three",
                registry_source="registry",
            ),
            McpListingHistory(
                server_id="srv3",
                changed_fields=None,
                lane="index",
                listing_sha256="sha-6",
                name="server three",
                registry_source="registry",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/listing-history/changed-fields-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 6, body
    assert len(body["buckets"]) >= 2, body
    assert body["unknown_bucket"]["observation_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for the listing-history changed-fields distribution API."""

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
    session.add(
        McpListingHistory(
            id=1,
            server_id="server-1",
            listing_sha256="sha-1",
            name="First listing",
            registry_source="registry",
            url="https://example.test/1",
            description="First description",
            changed_fields="name,url",
            lane="private",
        )
    )
    session.add(
        McpListingHistory(
            id=2,
            server_id="server-2",
            listing_sha256="sha-2",
            name="Second listing",
            registry_source="registry",
            url="https://example.test/2",
            description="Second description",
            changed_fields="description",
            lane="public",
        )
    )
    session.add(
        McpListingHistory(
            id=3,
            server_id="server-3",
            listing_sha256="sha-3",
            name="Third listing",
            registry_source="registry",
            url="https://example.test/3",
            description="Third description",
            changed_fields="name",
            lane="private",
        )
    )
    session.add(
        McpListingHistory(
            id=4,
            server_id="server-4",
            listing_sha256="sha-4",
            name="Fourth listing",
            registry_source="registry",
            url="https://example.test/4",
            description="Fourth description",
            changed_fields="",
            lane="public",
        )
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
    response = client.get("/api/listing-history/changed-fields-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 4, body

    fields = {item["field"]: item["count"] for item in body["distinct_fields"]}
    assert fields["name"] == 2, body
    assert fields["url"] == 1, body
    assert fields.get("description") == 1, body
    assert all(item["field"] for item in body["distinct_fields"]), body
    assert "" not in fields, body

    lanes = {item["lane"]: item["count"] for item in body["by_lane"]}
    assert lanes["public"] == 2, body
    assert lanes["private"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
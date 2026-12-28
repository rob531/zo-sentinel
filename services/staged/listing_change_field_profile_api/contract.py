"""Acceptance self-test for listing_change_field_profile_api."""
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

    s = TestingSession()
    s.add(
        McpListingHistory(
            server_id="srv1",
            listing_sha256="sha1",
            name="name,description",
            registry_source="registry-a",
            url="https://example.com/1",
            changed_fields="name,description",
            lane="primary",
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv2",
            listing_sha256="sha2",
            name="url",
            registry_source="registry-a",
            url="https://example.com/2",
            changed_fields="url",
            lane="primary",
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv3",
            listing_sha256="sha3",
            name="name,description,url",
            registry_source="registry-b",
            url="https://example.com/3",
            changed_fields="name,description,url",
            lane="secondary",
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv4",
            listing_sha256="sha4",
            name="empty",
            registry_source="registry-b",
            url="https://example.com/4",
            changed_fields="",
            lane="secondary",
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv5",
            listing_sha256="sha5",
            name="description",
            registry_source="registry-a",
            url="https://example.com/5",
            changed_fields="description",
            lane="primary",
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
    response = client.get("/api/listing/changed-fields/profile")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_changes"] == 4, body
    assert any(
        item["field"] == "description" and item["count"] == 3
        for item in body["by_field"]
    ), body
    assert any(
        item["field"] == "url" and item["count"] == 2
        for item in body["by_field"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
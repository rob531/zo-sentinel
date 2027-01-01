"""Acceptance self-test for the listing SHA-256 duplicate registry API."""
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
    from app.models import McpListingHistory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)

    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = testing_session()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpListingHistory(
                server_id="srv1",
                listing_sha256="deadbeef",
                name="Server One",
                registry_source="registry-a",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv2",
                listing_sha256="deadbeef",
                name="Server Two",
                registry_source="registry-b",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv3",
                listing_sha256="cafebabe",
                name="Server Three",
                registry_source="registry-c",
                observed_at=now,
            ),
        ]
    )
    session.commit()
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

    client = TestClient(app)
    response = client.get("/api/registry/listing-duplicates")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["duplicate_cluster_count"] == 1, body
    assert len(body["clusters"]) == 1, body

    cluster = body["clusters"][0]
    assert cluster["listing_sha256"] == "deadbeef", body
    assert cluster["server_count"] == 2, body

    server_ids = {server["server_id"] for server in cluster["servers"]}
    assert server_ids == {"srv1", "srv2"}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Contract acceptance self-test for listing_history_lane_shift_api."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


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

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                server_id="srv1",
                listing_sha256="sha1",
                name="Server One",
                registry_source="registry-a",
                url="https://example.test/srv1",
                description="",
                changed_fields="",
                lane="alpha",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv2",
                listing_sha256="sha2",
                name="Server Two",
                registry_source="registry-b",
                url="https://example.test/srv2",
                description="",
                changed_fields="name",
                lane="alpha",
                observed_at=now - timedelta(hours=1),
            ),
            McpListingHistory(
                server_id="srv3",
                listing_sha256="sha3",
                name="Server Three",
                registry_source="registry-a",
                url="https://example.test/srv3",
                description="",
                changed_fields="",
                lane="beta",
                observed_at=now - timedelta(hours=2),
            ),
            McpListingHistory(
                server_id="srv4",
                listing_sha256="sha4",
                name="Server Four",
                registry_source="registry-b",
                url="https://example.test/srv4",
                description="",
                changed_fields="",
                lane="beta",
                observed_at=now - timedelta(hours=3),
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
    response = client.get("/api/registry/lane-shift")
    assert response.status_code == 200, response.text

    body = response.json()
    assert {"days", "lanes", "registry_sources", "generated_at"} <= set(body), body
    assert len(body["lanes"]) == 2, body

    alpha = next((lane for lane in body["lanes"] if lane["lane"] == "alpha"), None)
    assert alpha is not None, body
    assert alpha["distinct_servers"] == 2, body
    assert alpha["changed_observation_count"] >= 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
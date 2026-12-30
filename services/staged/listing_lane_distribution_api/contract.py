from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone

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
    McpListingHistory.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                server_id="srv-1",
                listing_sha256="listing-registry-1",
                name="Registry Server One",
                lane="registry",
                observed_at=now - timedelta(days=1),
            ),
            McpListingHistory(
                server_id="srv-2",
                listing_sha256="listing-registry-2",
                name="Registry Server Two",
                lane="registry",
                observed_at=now - timedelta(days=1, hours=1),
            ),
            McpListingHistory(
                server_id="srv-3",
                listing_sha256="listing-community-1",
                name="Community Server",
                lane="community",
                observed_at=now - timedelta(days=2),
            ),
            McpListingHistory(
                server_id="srv-4",
                listing_sha256="listing-unknown-1",
                name="Unknown Lane Server",
                lane=None,
                observed_at=now - timedelta(days=2),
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

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(test_app)
    response = client.get("/api/listing/lane-distribution?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    lanes = {entry["lane"]: entry for entry in body["lanes"]}
    assert "registry" in lanes, body
    assert lanes["registry"]["observations"] >= 2, body
    assert lanes["registry"]["distinct_servers"] >= 1, body
    assert "unknown" in lanes, body
    assert lanes["unknown"]["observations"] == 1, body
    assert "generated_at" in body, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
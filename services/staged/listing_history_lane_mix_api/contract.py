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
    from app.models import Base, McpListingHistory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="srv1",
                listing_sha256="sha-srv1-alpha-1",
                name="Server One",
                lane="alpha",
                observed_at=now - timedelta(hours=3),
            ),
            McpListingHistory(
                id=2,
                server_id="srv2",
                listing_sha256="sha-srv2-alpha-1",
                name="Server Two",
                lane="alpha",
                observed_at=now - timedelta(hours=2),
            ),
            McpListingHistory(
                id=3,
                server_id="srv3",
                listing_sha256="sha-srv3-beta-1",
                name="Server Three",
                lane="beta",
                observed_at=now - timedelta(hours=1),
            ),
            McpListingHistory(
                id=4,
                server_id="srv3",
                listing_sha256="sha-srv3-unknown-1",
                name="Server Three",
                lane=None,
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
    response = client.get("/api/listing-history/lane-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_lanes"] == 3, body

    lanes = {entry["lane"]: entry for entry in body["lanes"]}
    assert set(lanes) == {"alpha", "beta", "unknown"}, body
    assert lanes["alpha"]["rows"] == 2, body
    assert lanes["alpha"]["servers"] == 2, body
    assert lanes["beta"]["rows"] == 1, body
    assert lanes["beta"]["servers"] == 1, body
    assert lanes["unknown"]["rows"] == 1, body
    assert lanes["unknown"]["servers"] == 1, body
    assert lanes["alpha"]["last_observed"], body
    assert lanes["beta"]["last_observed"], body
    assert lanes["unknown"]["last_observed"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
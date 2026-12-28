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
            server_id="srv1",
            listing_sha256="sha1",
            lane="github",
            registry_source="registry",
            observed_at=now - timedelta(minutes=2),
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv2",
            listing_sha256="sha2",
            lane="github",
            registry_source="registry",
            observed_at=now - timedelta(minutes=1),
        )
    )
    s.add(
        McpListingHistory(
            server_id="srv3",
            listing_sha256="sha3",
            lane="npm",
            registry_source="package",
            observed_at=now,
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
    response = client.get("/api/registry/listing-lane-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 3, body
    assert len(body["lanes"]) == 2, body
    github = next(item for item in body["lanes"] if item["lane"] == "github")
    assert github["observations"] == 2, body
    assert github["last_observed"] is not None, body
    assert isinstance(github["last_observed"], str), body
    assert github["last_observed"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
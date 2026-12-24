"""Acceptance self-test for freshness surface runtime ranking."""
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
    from app.models import FreshnessStat

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add(
        FreshnessStat(
            surface="registry_scan",
            payload='{"scanned": 12, "failed": 0}',
            computed_at=now,
            compute_seconds=42.5,
        )
    )
    session.add(
        FreshnessStat(
            surface="mesh_refresh",
            payload='{"items": 3}',
            computed_at=now,
            compute_seconds=1.5,
        )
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
    response = client.get("/api/freshness/surface-runtime-ranking")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["count"] == 2, body
    assert body["surfaces"][0]["surface"] == "registry_scan", body
    assert body["surfaces"][0]["compute_seconds"] == 42.5, body
    assert body["surfaces"][0]["stale"] is False, body
    assert body["surfaces"][0]["payload_keys"] == ["failed", "scanned"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
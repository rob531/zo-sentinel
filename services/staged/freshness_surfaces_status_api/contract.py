"""Acceptance self-test for freshness_surfaces_status_api."""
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
    from app.models import Base, FreshnessStat

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            FreshnessStat(
                surface="alpha",
                payload="{}",
                computed_at=now - timedelta(seconds=60),
                compute_seconds=1.25,
            ),
            FreshnessStat(
                surface="beta",
                payload="{}",
                computed_at=now - timedelta(seconds=120),
                compute_seconds=2.5,
            ),
            FreshnessStat(
                surface="gamma",
                payload="{}",
                computed_at=now - timedelta(seconds=3600),
                compute_seconds=3.75,
            ),
        ]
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

    with TestClient(app) as client:
        response = client.get("/api/freshness/surfaces")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 3, body
        assert body["stale_count"] == 1, body
        surfaces = [item["surface"] for item in body["surfaces"]]
        assert sorted(surfaces) == ["alpha", "beta", "gamma"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
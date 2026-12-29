"""Acceptance self-test for the cadence job run status mix API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, CadenceJobRun

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            CadenceJobRun(
                job="nightly-sync",
                status="ok",
                rows_affected=3,
                started_at=datetime(2025, 1, 1, 1, 0, tzinfo=timezone.utc),
                finished_at=datetime(2025, 1, 1, 1, 5, tzinfo=timezone.utc),
            ),
            CadenceJobRun(
                job="nightly-sync",
                status="ok",
                rows_affected=5,
                started_at=datetime(2025, 1, 2, 1, 0, tzinfo=timezone.utc),
                finished_at=datetime(2025, 1, 2, 1, 6, tzinfo=timezone.utc),
            ),
            CadenceJobRun(
                job="nightly-sync",
                status="failed",
                rows_affected=2,
                started_at=datetime(2025, 1, 3, 1, 0, tzinfo=timezone.utc),
                finished_at=datetime(2025, 1, 3, 1, 4, tzinfo=timezone.utc),
            ),
            CadenceJobRun(
                job="nightly-sync",
                status="failed",
                rows_affected=4,
                started_at=datetime(2025, 1, 4, 1, 0, tzinfo=timezone.utc),
                finished_at=datetime(2025, 1, 4, 1, 7, tzinfo=timezone.utc),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    with TestClient(app) as client:
        response = client.get(
            "/api/cadence/jobs/status-mix",
            params={"job": "nightly-sync"},
        )
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["job"] == "nightly-sync", body
    assert body["total_runs"] == 4, body
    statuses = {entry["status"]: entry for entry in body["statuses"]}
    assert statuses["ok"]["count"] == 2, body
    assert statuses["ok"]["rows_affected_total"] == 8, body
    assert statuses["failed"]["count"] == 2, body
    assert statuses["failed"]["rows_affected_total"] == 6, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
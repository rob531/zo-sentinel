"""Acceptance self-test for the cadence job runs status mix API."""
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
    session.add(
        CadenceJobRun(
            id=1,
            job="example-ok",
            status="ok",
            started_at=datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc),
            finished_at=datetime(2024, 1, 1, 12, 1, tzinfo=timezone.utc),
            rows_affected=3,
            detail="completed",
        )
    )
    session.add(
        CadenceJobRun(
            id=2,
            job="example-failed",
            status="failed",
            started_at=datetime(2024, 1, 1, 12, 2, tzinfo=timezone.utc),
            finished_at=None,
            rows_affected=0,
            detail="failed",
        )
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/cadence/status-mix")
    assert response.status_code == 200, response.text
    body = response.json()
    jobs = body["jobs"]
    assert len(jobs) == 2, body
    failed = next(job for job in jobs if job["job"] == "example-failed")
    assert failed["failed_runs"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
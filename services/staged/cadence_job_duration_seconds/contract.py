"""Acceptance self-test for the cadence_job_duration_seconds service."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="alpha",
                status="success",
                started_at=datetime(2024, 1, 1, 0, 0, 0),
                finished_at=datetime(2024, 1, 1, 0, 0, 10),
                rows_affected=0,
                detail="",
            ),
            CadenceJobRun(
                id=2,
                job="alpha",
                status="success",
                started_at=datetime(2024, 1, 1, 0, 1, 0),
                finished_at=datetime(2024, 1, 1, 0, 1, 20),
                rows_affected=0,
                detail="",
            ),
            CadenceJobRun(
                id=3,
                job="beta",
                status="success",
                started_at=datetime(2024, 1, 1, 0, 2, 0),
                finished_at=datetime(2024, 1, 1, 0, 2, 5),
                rows_affected=0,
                detail="",
            ),
            CadenceJobRun(
                id=4,
                job="beta",
                status="failed",
                started_at=datetime(2024, 1, 1, 0, 3, 0),
                finished_at=datetime(2024, 1, 1, 0, 3, 15),
                rows_affected=0,
                detail="",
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

    client = TestClient(app)
    response = client.get("/api/cadence/job-duration")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["job_count"] == 2, body
    assert len(body["jobs"]) == 2, body
    assert isinstance(body["generated_at"], str), body

    jobs = {entry["job"]: entry for entry in body["jobs"]}
    assert jobs["beta"]["failures"] == 1, body
    assert jobs["alpha"]["avg_seconds"] == 15.0, body
    assert jobs["beta"]["avg_seconds"] == 10.0, body
    assert body["jobs"][0]["avg_seconds"] >= body["jobs"][1]["avg_seconds"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
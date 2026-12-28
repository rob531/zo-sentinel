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
    from app.models import Base, CadenceJobRun

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    started = datetime(2025, 1, 1, 12, 0, 0)
    session = TestingSession()
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="alpha",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=2),
                rows_affected=10,
                detail="ok",
            ),
            CadenceJobRun(
                id=2,
                job="alpha",
                status="failed",
                started_at=started,
                finished_at=started + timedelta(seconds=4),
                rows_affected=3,
                detail="error",
            ),
            CadenceJobRun(
                id=3,
                job="beta",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=6),
                rows_affected=7,
                detail="ok",
            ),
            CadenceJobRun(
                id=4,
                job="beta",
                status="failed",
                started_at=started,
                finished_at=started + timedelta(seconds=8),
                rows_affected=5,
                detail="error",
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
    response = client.get("/api/cadence/job-run-status-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert "jobs" in body, body
    assert "total_runs" in body, body
    assert len(body["jobs"]) == 2, body
    assert body["total_runs"] == 4, body

    seeded_count = 4
    summed_statuses = sum(
        count
        for entry in body["jobs"]
        for count in entry["statuses"].values()
    )
    assert summed_statuses == seeded_count, body

    for entry in body["jobs"]:
        assert isinstance(entry["job"], str), body
        assert isinstance(entry["statuses"], dict), body
        assert isinstance(entry["runs"], int), body
        assert isinstance(entry["avg_seconds"], float), body
        assert entry["avg_seconds"] >= 0, body
        assert isinstance(entry["rows_affected"], int), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for the cadence job rows-affected band API."""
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
                status="finished",
                started_at=started,
                finished_at=started + timedelta(seconds=10),
                rows_affected=0,
                detail={},
            ),
            CadenceJobRun(
                id=2,
                job="alpha",
                status="finished",
                started_at=started,
                finished_at=started + timedelta(seconds=20),
                rows_affected=11,
                detail={},
            ),
            CadenceJobRun(
                id=3,
                job="beta",
                status="finished",
                started_at=started,
                finished_at=started + timedelta(seconds=30),
                rows_affected=1,
                detail={},
            ),
            CadenceJobRun(
                id=4,
                job="beta",
                status="finished",
                started_at=started,
                finished_at=started + timedelta(seconds=40),
                rows_affected=101,
                detail={},
            ),
        ]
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

    response = TestClient(app).get("/api/cadence/rows-affected-band")
    assert response.status_code == 200, response.text

    body = response.json()
    jobs = body["jobs"]
    assert isinstance(jobs, list), body
    assert {entry["job"] for entry in jobs} == {"alpha", "beta"}, body

    for entry in jobs:
        assert isinstance(entry["total_runs"], int), entry
        assert isinstance(entry["bands"], list), entry
        assert sum(band["count"] for band in entry["bands"]) == entry["total_runs"], entry
        assert isinstance(entry["avg_duration_seconds"], (int, float)), entry

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
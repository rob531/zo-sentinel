from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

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

    base_time = datetime(2024, 1, 1, 12, 0, 0)
    session = testing_session()
    session.add_all(
        [
            CadenceJobRun(
                job="scan",
                status="ok",
                started_at=base_time,
                finished_at=base_time + timedelta(minutes=1),
                rows_affected=5,
            ),
            CadenceJobRun(
                job="scan",
                status="ok",
                started_at=base_time + timedelta(minutes=2),
                finished_at=base_time + timedelta(minutes=3),
                rows_affected=2,
            ),
            CadenceJobRun(
                job="scan",
                status="failed",
                started_at=base_time + timedelta(minutes=4),
                finished_at=base_time + timedelta(minutes=5),
                rows_affected=1,
            ),
            CadenceJobRun(
                job="score",
                status="ok",
                started_at=base_time + timedelta(minutes=6),
                finished_at=base_time + timedelta(minutes=7),
                rows_affected=4,
            ),
            CadenceJobRun(
                job="score",
                status="ok",
                started_at=base_time + timedelta(minutes=8),
                finished_at=base_time + timedelta(minutes=9),
                rows_affected=3,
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

    client = TestClient(app)
    response = client.get("/api/cadence/jobs/status")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["jobs"]) == 2, body

    jobs = {entry["job"]: entry for entry in body["jobs"]}
    assert jobs["scan"]["status_counts"] == {"ok": 2, "failed": 1}, body
    assert jobs["scan"]["rows_affected_total"] == 8, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
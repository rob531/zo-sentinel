"""Acceptance self-test for the cadence job rows-affected profile service."""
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

    now = datetime.utcnow()
    session = testing_session()
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="scoring",
                status="completed",
                started_at=now,
                finished_at=now + timedelta(seconds=1),
                rows_affected=3,
                detail=None,
            ),
            CadenceJobRun(
                id=2,
                job="scoring",
                status="completed",
                started_at=now,
                finished_at=now + timedelta(seconds=1),
                rows_affected=2,
                detail=None,
            ),
            CadenceJobRun(
                id=3,
                job="ingest",
                status="completed",
                started_at=now,
                finished_at=now + timedelta(seconds=1),
                rows_affected=1,
                detail=None,
            ),
            CadenceJobRun(
                id=4,
                job="ingest",
                status="failed",
                started_at=now,
                finished_at=now + timedelta(seconds=1),
                rows_affected=None,
                detail=None,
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
    response = client.get("/api/cadence/jobs/rows-affected")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["jobs"]) == 2, body
    scoring = next(job for job in body["jobs"] if job["job"] == "scoring")
    assert scoring["total_rows_affected"] == 5, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
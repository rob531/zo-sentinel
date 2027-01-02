"""Acceptance self-test for the cadence job status detail API."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = testing_session()
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="nightly-import",
                status="success",
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=2, minutes=-1),
                rows_affected=10,
                detail={},
            ),
            CadenceJobRun(
                id=2,
                job="nightly-import",
                status="success",
                started_at=now - timedelta(hours=1),
                finished_at=now - timedelta(hours=1, minutes=-1),
                rows_affected=10,
                detail={},
            ),
            CadenceJobRun(
                id=3,
                job="nightly-import",
                status="failed",
                started_at=now - timedelta(minutes=30),
                finished_at=now - timedelta(minutes=29),
                rows_affected=0,
                detail={"reason": "upstream timeout", "attempt": 2},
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
    response = client.get("/api/cadence/job-runs")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_runs"] == 3, body
    assert any(
        item["status"] == "failed" and item["runs"] == 1
        for item in body["status_counts"]
    ), body
    assert len(body["recent_failures"]) == 1, body
    assert body["recent_failures"][0]["detail"] == {
        "reason": "upstream timeout",
        "attempt": 2,
    }, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
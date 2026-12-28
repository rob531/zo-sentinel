"""Contract self-test for the cadence job run status profile API."""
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
                job="alpha",
                status="success",
                started_at=datetime(2025, 1, 1, 10, 0, 0),
                finished_at=datetime(2025, 1, 1, 10, 0, 10),
                rows_affected=10,
                detail={"source": "contract"},
            ),
            CadenceJobRun(
                job="alpha",
                status="failed",
                started_at=datetime(2025, 1, 1, 11, 0, 0),
                finished_at=datetime(2025, 1, 1, 11, 0, 5),
                rows_affected=5,
                detail={"source": "contract"},
            ),
            CadenceJobRun(
                job="beta",
                status="success",
                started_at=datetime(2025, 1, 1, 12, 0, 0),
                finished_at=datetime(2025, 1, 1, 12, 0, 7),
                rows_affected=7,
                detail={"source": "contract"},
            ),
            CadenceJobRun(
                job="beta",
                status="running",
                started_at=datetime(2025, 1, 1, 13, 0, 0),
                finished_at=None,
                rows_affected=2,
                detail={"source": "contract"},
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/profile/cadence-job-runs")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["jobs"]) == 2, body

    jobs = {item["job"]: item for item in body["jobs"]}
    assert jobs["alpha"]["status_counts"]["success"] == 1, body
    assert jobs["alpha"]["rows_affected_total"] == 15, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
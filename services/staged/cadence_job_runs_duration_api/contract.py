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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    started = datetime(2024, 1, 1, 12, 0, 0)
    session = testing_session()
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="alpha",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=12),
                rows_affected=7,
                detail="single run",
            ),
            CadenceJobRun(
                id=2,
                job="beta",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=10),
                rows_affected=3,
                detail="beta run one",
            ),
            CadenceJobRun(
                id=3,
                job="beta",
                status="failed",
                started_at=started,
                finished_at=started + timedelta(seconds=20),
                rows_affected=2,
                detail="beta run two",
            ),
            CadenceJobRun(
                id=4,
                job="beta",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=30),
                rows_affected=5,
                detail="beta run three",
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
    response = client.get("/api/cadence/jobs/duration")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["jobs"]) == 2, body

    alpha = next(item for item in body["jobs"] if item["job"] == "alpha")
    assert alpha["avg_duration_seconds"] == 12.0, body
    assert alpha["runs"] == 1, body
    assert alpha["max_duration_seconds"] == 12.0, body
    assert alpha["failure_share"] == 0.0, body
    assert alpha["total_rows_affected"] == 7, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
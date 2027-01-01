"""Acceptance self-test for the cadence job rows-affected summary API."""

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                CadenceJobRun(
                    job="alpha",
                    status="completed",
                    started_at=now,
                    finished_at=now,
                    rows_affected=5,
                    detail="first run",
                ),
                CadenceJobRun(
                    job="alpha",
                    status="completed",
                    started_at=now,
                    finished_at=now,
                    rows_affected=7,
                    detail="second run",
                ),
                CadenceJobRun(
                    job="beta",
                    status="completed",
                    started_at=now,
                    finished_at=now,
                    rows_affected=None,
                    detail="no rows affected",
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/cadence/rows-affected-summary")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["jobs"]) == 2, body

    jobs = {item["job"]: item for item in body["jobs"]}
    assert "alpha" in jobs, body
    assert jobs["alpha"]["total_rows"] == 12, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
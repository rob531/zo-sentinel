"""Acceptance self-test for the cadence zero-row-rate API."""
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

    now = datetime.now()
    session = testing_session()
    try:
        for offset, job, rows_affected in (
            (0, "score_ingest", 0),
            (1, "score_ingest", 0),
            (2, "score_ingest", 0),
            (0, "listing_scan", 10),
            (1, "listing_scan", 20),
            (2, "listing_scan", 30),
        ):
            started_at = now - timedelta(days=offset, minutes=1)
            session.add(
                CadenceJobRun(
                    id=offset + (100 if job == "listing_scan" else 1),
                    job=job,
                    status="success",
                    started_at=started_at,
                    finished_at=started_at + timedelta(seconds=30),
                    rows_affected=rows_affected,
                    detail="acceptance seed",
                )
            )
        session.commit()
    finally:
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
    response = client.get("/api/cadence/zero-row-rate")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_runs"] == 6, body
    assert len(body["jobs"]) == 2, body

    jobs = {entry["job"]: entry for entry in body["jobs"]}
    assert jobs["score_ingest"]["zero_rows_runs"] == 3, body
    assert jobs["score_ingest"]["zero_effect_rate"] == 1.0, body
    assert jobs["score_ingest"]["mean_rows_when_working"] == 0.0, body
    assert jobs["listing_scan"]["mean_rows_when_working"] == 20.0, body
    assert "score_ingest" in body["stuck_jobs"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)
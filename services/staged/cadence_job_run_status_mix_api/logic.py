"""logic.py -- cadence job run status mix data and computation layer."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def get_status_mix(db: Session, job: str) -> Dict[str, Any]:
    """Return status counts and aggregate row impact for one cadence job."""
    rows = db.execute(
        select(
            CadenceJobRun.status,
            func.count(CadenceJobRun.id).label("run_count"),
            func.max(CadenceJobRun.finished_at).label("last_finished_at"),
            func.coalesce(func.sum(CadenceJobRun.rows_affected), 0).label(
                "rows_affected_total"
            ),
        )
        .where(CadenceJobRun.job == job)
        .group_by(CadenceJobRun.status)
        .order_by(CadenceJobRun.status)
    ).all()

    statuses = [
        {
            "status": status,
            "count": int(run_count),
            "last_finished_at": last_finished_at,
            "rows_affected_total": int(rows_affected_total or 0),
        }
        for status, run_count, last_finished_at, rows_affected_total in rows
    ]

    return {
        "statuses": statuses,
        "total_runs": sum(item["count"] for item in statuses),
    }


def job_status_mix(db: Session, job: str) -> Dict[str, Any]:
    """Compatibility name for the job status-mix computation."""
    return get_status_mix(db, job)


def status_mix(db: Session, job: str) -> Dict[str, Any]:
    """Compatibility name for the job status-mix computation."""
    return get_status_mix(db, job)


def _self_test() -> None:
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    try:
        CadenceJobRun.__table__.create(engine)

        with SessionLocal() as session:
            session.add_all(
                [
                    CadenceJobRun(
                        id=1,
                        job="demo",
                        started_at=datetime(2024, 1, 1, 9, 0, 0),
                        finished_at=datetime(2024, 1, 1, 9, 5, 0),
                        status="ok",
                        rows_affected=3,
                    ),
                    CadenceJobRun(
                        id=2,
                        job="demo",
                        started_at=datetime(2024, 1, 1, 10, 0, 0),
                        finished_at=datetime(2024, 1, 1, 10, 5, 0),
                        status="ok",
                        rows_affected=4,
                    ),
                    CadenceJobRun(
                        id=3,
                        job="demo",
                        started_at=datetime(2024, 1, 1, 11, 0, 0),
                        finished_at=datetime(2024, 1, 1, 11, 5, 0),
                        status="failed",
                        rows_affected=1,
                    ),
                    CadenceJobRun(
                        id=4,
                        job="demo",
                        started_at=datetime(2024, 1, 1, 12, 0, 0),
                        status="failed",
                        rows_affected=2,
                    ),
                ]
            )
            session.commit()

        def override_get_session():
            with SessionLocal() as session:
                yield session

        that_app = FastAPI()
        that_app.dependency_overrides[get_session] = override_get_session

        @that_app.get("/api/cadence/jobs/status-mix")
        def read_status_mix(job: str, db: Session = Depends(get_session)):
            return {"job": job, **get_status_mix(db, job)}

        response = TestClient(that_app).get(
            "/api/cadence/jobs/status-mix", params={"job": "demo"}
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["job"] == "demo"
        assert payload["total_runs"] == 4
        by_status = {item["status"]: item for item in payload["statuses"]}
        assert by_status["ok"]["count"] == 2
        assert by_status["ok"]["rows_affected_total"] == 7
        assert by_status["failed"]["count"] == 2
        assert by_status["failed"]["rows_affected_total"] == 3
        print("PASS")
    finally:
        engine.dispose()


if __name__ == "__main__":
    _self_test()
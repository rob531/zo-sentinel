"""Data and computation layer for cadence job activity."""

from __future__ import annotations

from typing import Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import CadenceJobRun


def get_top_jobs(db: Session, limit: int = 10) -> list[Dict[str, object]]:
    """Return the most active cadence jobs and their recent run statistics."""
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ValueError("limit must be an integer")
    limit = max(1, min(limit, 50))

    run_count = func.count(CadenceJobRun.id).label("run_count")
    failure_count = func.sum(
        case((CadenceJobRun.status != "success", 1), else_=0)
    ).label("failure_count")
    rows_affected_total = func.coalesce(
        func.sum(CadenceJobRun.rows_affected), 0
    ).label("rows_affected_total")
    last_started_at = func.max(CadenceJobRun.started_at).label("last_started_at")

    statement = (
        select(
            CadenceJobRun.job,
            run_count,
            failure_count,
            rows_affected_total,
            last_started_at,
        )
        .group_by(CadenceJobRun.job)
        .order_by(run_count.desc(), last_started_at.desc())
        .limit(limit)
    )

    rows = db.execute(statement).mappings().all()
    return [
        {
            "job": row["job"],
            "run_count": int(row["run_count"] or 0),
            "failure_count": int(row["failure_count"] or 0),
            "rows_affected_total": int(row["rows_affected_total"] or 0),
            "last_started_at": row["last_started_at"],
        }
        for row in rows
    ]


# Keep a concise alias for routers that use the shorter service name.
top_jobs = get_top_jobs


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                CadenceJobRun(
                    job="daily-index",
                    status="success",
                    started_at=datetime(2024, 1, 1, 0, 0, 0),
                    finished_at=datetime(2024, 1, 1, 0, 5, 0),
                    rows_affected=10,
                    detail="ok",
                ),
                CadenceJobRun(
                    job="daily-index",
                    status="failed",
                    started_at=datetime(2024, 1, 2, 0, 0, 0),
                    finished_at=datetime(2024, 1, 2, 0, 1, 0),
                    rows_affected=0,
                    detail="failure",
                ),
                CadenceJobRun(
                    job="weekly-refresh",
                    status="success",
                    started_at=datetime(2024, 1, 3, 0, 0, 0),
                    finished_at=datetime(2024, 1, 3, 0, 2, 0),
                    rows_affected=5,
                    detail="ok",
                ),
            ]
        )
        db.commit()

        that_app = FastAPI()

        @that_app.get("/api/cadence/jobs/top")
        def cadence_jobs_top(limit: int = 10, db: Session = Depends(get_session)):
            jobs = get_top_jobs(db, limit)
            return {"limit": limit, "count": len(jobs), "jobs": jobs}

        def override_get_session():
            return db

        that_app.dependency_overrides[get_session] = override_get_session

        with TestClient(that_app) as client:
            response = client.get("/api/cadence/jobs/top?limit=10")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["count"] == 2
            assert payload["jobs"][0]["job"] == "daily-index"
            assert payload["jobs"][0]["run_count"] == 2
            assert payload["jobs"][0]["failure_count"] == 1

    print("PASS")
"""logic.py -- the service's data/computation layer (one concern, one file).

The query uses the real CadenceJobRun model and the application's SQLAlchemy
session. UTC hour extraction is performed after the portable ORM query so the
same logic works with PostgreSQL and the self-test database.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _utc_hour(value: datetime) -> int:
    """Return the UTC hour of a datetime, treating naive values as UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.hour


def get_start_hour_histogram(
    db: Session, job: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Return start-hour histograms for cadence jobs.

    When ``job`` is supplied, only that job is selected using a bound ORM
    parameter. Otherwise, all jobs are returned, sorted by job name.
    """
    statement = select(CadenceJobRun.job, CadenceJobRun.started_at)
    if job is not None:
        statement = statement.where(CadenceJobRun.job == job)

    rows = db.execute(statement).all()
    grouped: dict[str, dict[int, int]] = {}

    for job_name, started_at in rows:
        if started_at is None:
            continue
        job_name = str(job_name)
        hour = _utc_hour(started_at)
        grouped.setdefault(job_name, {})
        grouped[job_name][hour] = grouped[job_name].get(hour, 0) + 1

    jobs: list[dict[str, Any]] = []
    for job_name in sorted(grouped):
        counts = grouped[job_name]
        hours = [
            {"hour": hour, "count": counts[hour]}
            for hour in sorted(counts)
        ]
        jobs.append(
            {
                "job": job_name,
                "hours": hours,
                "total": sum(counts.values()),
            }
        )

    return {"jobs": jobs}


def start_hour_histogram(
    db: Session, job: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Compatibility alias for :func:`get_start_hour_histogram`."""
    return get_start_hour_histogram(db, job)


if __name__ == "__main__":
    from datetime import timedelta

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
    CadenceJobRun.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = session_factory()

    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    db.add_all(
        [
            CadenceJobRun(
                id=1,
                job="mcp_scanner",
                status="success",
                started_at=base + timedelta(hours=3),
            ),
            CadenceJobRun(
                id=2,
                job="mcp_scanner",
                status="success",
                started_at=base + timedelta(hours=3),
            ),
            CadenceJobRun(
                id=3,
                job="mcp_scanner",
                status="success",
                started_at=base + timedelta(hours=15),
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/cadence/jobs/start-hour-histogram")
    def histogram(
        job: str | None = None,
        session: Session = Depends(get_session),
    ) -> dict[str, list[dict[str, Any]]]:
        return get_start_hour_histogram(session, job)

    that_app.dependency_overrides[get_session] = lambda: db

    with TestClient(that_app) as client:
        response = client.get(
            "/api/cadence/jobs/start-hour-histogram",
            params={"job": "mcp_scanner"},
        )
        assert response.status_code == 200
        payload = response.json()
        scanner = payload["jobs"][0]
        assert scanner["job"] == "mcp_scanner"
        assert scanner["hours"] == [
            {"hour": 3, "count": 2},
            {"hour": 15, "count": 1},
        ]
        assert scanner["total"] == 3

    print("PASS")
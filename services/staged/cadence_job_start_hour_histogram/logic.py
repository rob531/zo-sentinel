from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _utc_hour(value: datetime) -> int:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.hour


def cadence_job_start_hour_histogram(db: Session, days: int = 7) -> Dict[str, Any]:
    """Build the UTC hour histogram and per-job status breakdown."""
    days = max(1, int(days))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
        ).where(CadenceJobRun.started_at >= cutoff)
    ).all()

    hour_counts = Counter()
    status_counts = Counter()

    for job, status, started_at in rows:
        hour_counts[_utc_hour(started_at)] += 1
        status_counts[(str(job), str(status))] += 1

    hours = [
        {"hour": hour, "count": int(hour_counts.get(hour, 0))}
        for hour in range(24)
    ]
    jobs = [
        {"job": job, "status": status, "count": int(count)}
        for (job, status), count in sorted(status_counts.items())
    ]

    return {
        "days": days,
        "hours": hours,
        "jobs": jobs,
    }


job_start_hour_histogram = cadence_job_start_hour_histogram
get_job_start_hour_histogram = cadence_job_start_hour_histogram
get_cadence_job_start_hour_histogram = cadence_job_start_hour_histogram


if __name__ == "__main__":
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
    session_factory = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    day = now - timedelta(days=1)

    with session_factory() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="nightly",
                    status="success",
                    started_at=day.replace(hour=3),
                    finished_at=day.replace(hour=3, minute=5),
                    rows_affected=10,
                    detail=None,
                ),
                CadenceJobRun(
                    id=2,
                    job="nightly",
                    status="failure",
                    started_at=day.replace(hour=3, minute=10),
                    finished_at=day.replace(hour=3, minute=12),
                    rows_affected=0,
                    detail=None,
                ),
                CadenceJobRun(
                    id=3,
                    job="daily",
                    status="success",
                    started_at=day.replace(hour=14),
                    finished_at=day.replace(hour=14, minute=4),
                    rows_affected=20,
                    detail=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/cadence/job-start-hour-histogram")
    def endpoint(days: int = 7, db: Session = Depends(get_session)):
        return cadence_job_start_hour_histogram(db, days)

    with TestClient(that_app) as client:
        response = client.get("/api/cadence/job-start-hour-histogram")
        assert response.status_code == 200
        payload = response.json()
        assert payload["days"] == 7
        assert len(payload["hours"]) == 24
        assert payload["hours"][3]["count"] == 2
        assert payload["hours"][14]["count"] == 1
        assert payload["jobs"]

    engine.dispose()
    print("PASS")
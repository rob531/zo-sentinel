"""logic.py -- data/computation for the cadence_job_runs_recent_window_api service.

Provides a pure function that operates over a SQLAlchemy Session (from app.db)
and returns the contract payload expected by the router. No raw SQL strings,
no stub models – only the real CadenceJobRun model.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import CadenceJobRun


def _median(values: List[float]) -> float:
    """Return the median of a list of numbers (empty list returns 0)."""
    n = len(values)
    if n == 0:
        return 0.0
    sorted_vals = sorted(values)
    mid = n // 2
    if n % 2:
        return float(sorted_vals[mid])
    return (sorted_vals[mid - 1] + sorted_vals[mid]) / 2.0


def recent_window_stats(db: Session, hours: int = 24) -> Dict[str, Any]:
    """
    Compute statistics for CadenceJobRun rows whose ``started_at`` falls within the
    last ``hours`` (capped at 168). Returns a dict matching the API contract.

    Structure:
        {
            "hours": int,
            "jobs": [
                {
                    "job": str,
                    "runs": int,
                    "rows_affected": int,
                    "median_duration_seconds": float,
                    "max_duration_seconds": float,
                },
                ...
            ],
            "statuses": [
                {"status": str, "count": int},
                ...
            ],
            "total_runs": int,
            "recent_runs": [
                {
                    "job": str,
                    "status": str,
                    "started_at": datetime,
                    "finished_at": datetime | None,
                    "rows_affected": int | None,
                },
                ...
            ],
        }
    """
    # enforce limits
    hours = max(0, min(hours, 168))

    now = datetime.datetime.utcnow()
    cutoff = now - datetime.timedelta(hours=hours)

    # fetch all rows in the window
    rows = db.execute(
        select(CadenceJobRun)
        .where(CadenceJobRun.started_at >= cutoff)
        .order_by(CadenceJobRun.started_at.desc())
    ).scalars().all()

    total_runs = len(rows)

    # aggregates per job
    job_agg: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "runs": 0,
            "rows_affected": 0,
            "durations": [],  # seconds
        }
    )

    # status counts
    status_counts: Dict[str, int] = defaultdict(int)

    recent_runs: List[Dict[str, Any]] = []

    for r in rows:
        # per‑job aggregation
        agg = job_agg[r.job]
        agg["runs"] += 1
        agg["rows_affected"] += r.rows_affected or 0
        if r.finished_at and r.started_at:
            duration = (r.finished_at - r.started_at).total_seconds()
            agg["durations"].append(duration)

        # status aggregation
        status_counts[r.status] += 1

        # recent runs list entry
        recent_runs.append(
            {
                "job": r.job,
                "status": r.status,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "rows_affected": r.rows_affected,
            }
        )

    # build jobs list
    jobs_list: List[Dict[str, Any]] = []
    for job_name, agg in job_agg.items():
        durations = agg["durations"]
        jobs_list.append(
            {
                "job": job_name,
                "runs": agg["runs"],
                "rows_affected": agg["rows_affected"],
                "median_duration_seconds": _median(durations),
                "max_duration_seconds": max(durations) if durations else 0.0,
            }
        )

    # build statuses list
    statuses_list = [{"status": s, "count": c} for s, c in status_counts.items()]

    return {
        "hours": hours,
        "jobs": jobs_list,
        "statuses": statuses_list,
        "total_runs": total_runs,
        "recent_runs": recent_runs,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # In‑memory SQLite for the self‑test only
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Helper to create a CadenceJobRun row
    def add_run(
        sess,
        *,
        job: str,
        status: str,
        started_offset_seconds: int,
        duration_seconds: int | None,
        rows_affected: int | None = None,
        detail: str | None = None,
    ):
        now = datetime.datetime.utcnow()
        started = now - datetime.timedelta(seconds=started_offset_seconds)
        finished = (
            started + datetime.timedelta(seconds=duration_seconds)
            if duration_seconds is not None
            else None
        )
        run = CadenceJobRun(
            job=job,
            status=status,
            started_at=started,
            finished_at=finished,
            rows_affected=rows_affected,
            detail=detail,
        )
        sess.add(run)

    # Seed 10 rows across 3 jobs and 2 statuses
    with SessionLocal() as sess:
        # Job A – 4 runs, durations 30, 60, 60, 90 seconds (median 60)
        add_run(sess, job="A", status="success", started_offset_seconds=3600, duration_seconds=30)
        add_run(sess, job="A", status="success", started_offset_seconds=3500, duration_seconds=60)
        add_run(sess, job="A", status="failure", started_offset_seconds=3400, duration_seconds=60)
        add_run(sess, job="A", status="success", started_offset_seconds=3300, duration_seconds=90)

        # Job B – 3 runs
        add_run(sess, job="B", status="success", started_offset_seconds=3200, duration_seconds=45)
        add_run(sess, job="B", status="failure", started_offset_seconds=3100, duration_seconds=55)
        add_run(sess, job="B", status="success", started_offset_seconds=3000, duration_seconds=65)

        # Job C – 3 runs
        add_run(sess, job="C", status="failure", started_offset_seconds=2900, duration_seconds=40)
        add_run(sess, job="C", status="failure", started_offset_seconds=2800, duration_seconds=50)
        add_run(sess, job="C", status="success", started_offset_seconds=2700, duration_seconds=70)

        sess.commit()

        # Run the logic
        result = recent_window_stats(sess, hours=24)

        # Assertions per acceptance criteria
        assert result["total_runs"] == 10, "total_runs should be 10"
        # Find job A entry
        job_a = next(j for j in result["jobs"] if j["job"] == "A")
        assert job_a["runs"] == 4, "Job A should have 4 runs"
        assert job_a["median_duration_seconds"] == 60.0, "Job A median duration should be 60"

        # Hours defaulted / capped
        assert result["hours"] == 24, "Hours should be 24"

        print("PASS")
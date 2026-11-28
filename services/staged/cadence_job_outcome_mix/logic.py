"""logic.py -- data/computation for the cadence_job_outcome_mix service.

Provides a pure function that aggregates CadenceJobRun records over the last
`days` days. The router (services/staged/cadence_job_outcome_mix/router.py)
exposes the result via a FastAPI endpoint.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _duration_seconds(start: datetime, end: datetime) -> float:
    """Return the duration between two aware datetimes in seconds."""
    return (end - start).total_seconds()


def cadence_job_outcome_mix(db: Session, days: int) -> Dict:
    """
    Aggregate CadenceJobRun rows from the last ``days`` days.

    Returns a mapping compatible with the service contract:
    {
        "days": <int>,
        "jobs": [
            {
                "job": <str>,
                "runs": <int>,
                "status_counts": {<status>: <int>, ...},
                "rows_affected": <int>,
                "avg_duration_seconds": <float | None>,
            },
            ...
        ],
    }
    The ``jobs`` list is ordered by ``runs`` descending and limited to the
    newest 50 jobs.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # Pull the relevant rows in one query.
    rows = db.execute(
        select(CadenceJobRun)
        .where(CadenceJobRun.started_at >= cutoff)
    ).scalars().all()

    # Aggregate per job.
    agg: Dict[str, Dict] = {}
    for row in rows:
        job_key = row.job
        if job_key not in agg:
            agg[job_key] = {
                "runs": 0,
                "status_counts": defaultdict(int),
                "rows_affected_sum": 0,
                "duration_total": 0.0,
                "duration_count": 0,
            }

        rec = agg[job_key]
        rec["runs"] += 1
        rec["status_counts"][row.status] += 1
        if row.rows_affected is not None:
            rec["rows_affected_sum"] += int(row.rows_affected)

        if row.started_at and row.finished_at:
            rec["duration_total"] += _duration_seconds(row.started_at, row.finished_at)
            rec["duration_count"] += 1

    # Build the final list.
    jobs_list: List[Dict] = []
    for job, data in agg.items():
        avg_duration = (
            data["duration_total"] / data["duration_count"]
            if data["duration_count"] > 0
            else None
        )
        jobs_list.append(
            {
                "job": job,
                "runs": data["runs"],
                "status_counts": dict(data["status_counts"]),
                "rows_affected": data["rows_affected_sum"],
                "avg_duration_seconds": avg_duration,
            }
        )

    # Sort and limit.
    jobs_list.sort(key=lambda x: x["runs"], reverse=True)
    jobs_list = jobs_list[:50]

    return {"days": days, "jobs": jobs_list}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # The self‑test builds an in‑memory SQLite DB, creates the CadenceJobRun
    # table, seeds three rows, runs the aggregation and checks the contract.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Create a temporary SQLite engine and bind the metadata.
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    # Import the Base that holds the metadata; app.db typically exports it.
    # If not exported, we fall back to CadenceJobRun.__table__.metadata.
    try:
        from app.db import Base  # type: ignore
    except Exception:  # pragma: no cover
        Base = CadenceJobRun.__table__.metadata  # type: ignore

    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, future=True)

    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        # Seed rows.
        rows = [
            CadenceJobRun(
                id=1,
                job="job_alpha",
                status="success",
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=1, minutes=50),
                rows_affected=10,
                detail="first run",
            ),
            CadenceJobRun(
                id=2,
                job="job_alpha",
                status="failure",
                started_at=now - timedelta(hours=1),
                finished_at=now - timedelta(minutes=55),
                rows_affected=5,
                detail="second run",
            ),
            CadenceJobRun(
                id=3,
                job="job_beta",
                status="success",
                started_at=now - timedelta(days=1, hours=1),
                finished_at=now - timedelta(days=1),
                rows_affected=7,
                detail="only run",
            ),
        ]
        session.add_all(rows)
        session.commit()

        # Run the logic.
        result = cadence_job_outcome_mix(session, days=7)

        # ---- Assertions ----
        assert result["days"] == 7, "days not echoed correctly"
        job_names = {j["job"] for j in result["jobs"]}
        assert "job_alpha" in job_names, "job_alpha missing"
        assert "job_beta" in job_names, "job_beta missing"

        # Sum rows_affected across all jobs.
        total_rows = sum(j["rows_affected"] for j in result["jobs"])
        assert total_rows == 22, f"rows_affected sum mismatch: {total_rows}"

        # Verify status_counts contain seeded statuses.
        for job in result["jobs"]:
            if job["job"] == "job_alpha":
                assert job["status_counts"].get("success", 0) == 1
                assert job["status_counts"].get("failure", 0) == 1
            if job["job"] == "job_beta":
                assert job["status_counts"].get("success", 0) == 1

        print("PASS")
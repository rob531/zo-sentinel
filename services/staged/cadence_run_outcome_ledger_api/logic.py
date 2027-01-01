"""logic.py -- data/computation layer for cadence_run_outcome_ledger_api.

Provides a single pure function that aggregates CadenceJobRun records over a
time window and optional job filter. The router (in this service) calls this
function; the contract test can invoke it directly.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _median(values: List[float]) -> Optional[float]:
    if not values:
        return None
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    mid = n // 2
    if n % 2 == 1:
        return float(sorted_vals[mid])
    return float((sorted_vals[mid - 1] + sorted_vals[mid]) / 2.0)


def _p95(values: List[float]) -> Optional[float]:
    if not values:
        return None
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    # 95th percentile index (0‑based). Use ceil to mimic typical definition.
    idx = min(int((0.95 * n) - 1), n - 1)
    return float(sorted_vals[idx])


def get_cadence_outcome_ledger(
    db: Session,
    *,
    job: Optional[str] = None,
    days: int = 7,
) -> Dict[str, Any]:
    """Aggregate CadenceJobRun rows.

    Returns a dict matching the contract response schema.
    """
    now = datetime.datetime.utcnow()
    cutoff = now - datetime.timedelta(days=days)

    stmt = select(
        CadenceJobRun.job,
        CadenceJobRun.status,
        CadenceJobRun.started_at,
        CadenceJobRun.finished_at,
        CadenceJobRun.rows_affected,
    ).where(CadenceJobRun.started_at >= cutoff)

    if job is not None:
        stmt = stmt.where(CadenceJobRun.job == job)

    rows = db.execute(stmt).all()

    per_job: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "runs": 0,
            "status_counts": {"success": 0, "failed": 0, "other": 0},
            "durations": [],
            "null_rows_affected": 0,
            "last_started_at": None,
        }
    )

    for (
        job_name,
        status,
        started_at,
        finished_at,
        rows_affected,
    ) in rows:
        agg = per_job[job_name]
        agg["runs"] += 1

        # status counts
        if status == "success":
            agg["status_counts"]["success"] += 1
        elif status == "failed":
            agg["status_counts"]["failed"] += 1
        else:
            agg["status_counts"]["other"] += 1

        # duration (exclude unfinished)
        if finished_at is not None and started_at is not None:
            duration = (finished_at - started_at).total_seconds()
            agg["durations"].append(duration)

        # null rows_affected
        if rows_affected is None:
            agg["null_rows_affected"] += 1

        # last_started_at
        if (
            agg["last_started_at"] is None
            or started_at > agg["last_started_at"]
        ):
            agg["last_started_at"] = started_at

    jobs_out: List[Dict[str, Any]] = []
    for job_name, agg in per_job.items():
        runs = agg["runs"]
        success_cnt = agg["status_counts"]["success"]
        success_rate = float(success_cnt) / runs if runs else 0.0

        median = _median(agg["durations"])
        p95 = _p95(agg["durations"])

        jobs_out.append(
            {
                "job": job_name,
                "runs": runs,
                "status_counts": agg["status_counts"],
                "success_rate": success_rate,
                "median_duration_s": median,
                "p95_duration_s": p95,
                "null_rows_affected": agg["null_rows_affected"],
                "last_started_at": agg["last_started_at"].isoformat()
                if agg["last_started_at"]
                else None,
            }
        )

    return {"days": days, "jobs": jobs_out}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # Local test uses an in‑memory SQLite DB; overrides the real get_session.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Build a temporary engine and session factory.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=engine)

    # Create tables.
    CadenceJobRun.metadata.create_all(engine)

    # Dependency override.
    def get_test_session() -> Session:  # pragma: no cover
        with TestSession() as s:
            yield s

    # Seed data.
    now = datetime.datetime.utcnow()
    with TestSession() as sess:
        # Job A – four runs (3 success, 1 failed)
        durations_a = [10, 20, 30, 40]  # seconds
        for i, dur in enumerate(durations_a):
            started = now - datetime.timedelta(seconds=dur)
            finished = started + datetime.timedelta(seconds=dur)
            status = "success" if i < 3 else "failed"
            rows_affected = 1 if status == "success" else 0
            sess.add(
                CadenceJobRun(
                    job="jobA",
                    status=status,
                    started_at=started,
                    finished_at=finished,
                    rows_affected=rows_affected,
                    detail={},  # placeholder JSON
                )
            )
        # Job B – one unfinished run
        started_b = now - datetime.timedelta(seconds=15)
        sess.add(
            CadenceJobRun(
                job="jobB",
                status="running",
                started_at=started_b,
                finished_at=None,
                rows_affected=None,
                detail={},
            )
        )
        sess.commit()

        # Run the aggregation.
        result = get_cadence_outcome_ledger(sess)

    # Assertions per contract.
    job_a = next(j for j in result["jobs"] if j["job"] == "jobA")
    assert abs(job_a["success_rate"] - 0.75) < 1e-9, "success_rate mismatch"
    assert job_a["median_duration_s"] == 25.0, "median duration mismatch"
    assert job_a["null_rows_affected"] == 0, "null rows_affected mismatch for jobA"

    job_b = next(j for j in result["jobs"] if j["job"] == "jobB")
    assert job_b["null_rows_affected"] == 1, "null rows_affected mismatch for jobB"

    print("PASS")
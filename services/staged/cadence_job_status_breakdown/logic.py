"""logic.py -- data/computation layer for the cadence_job_status_breakdown service.

Provides a pure function that aggregates CadenceJobRun records into a
structured breakdown per job and overall totals.  The router imports this
function and supplies a SQLAlchemy Session via the app's `get_session`
dependency.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CadenceJobRun


def cadence_job_status_breakdown(db: Session) -> Dict:
    """Return a breakdown of CadenceJobRun records.

    Structure:
        {
            "jobs": [
                {
                    "job": <job name>,
                    "status_counts": {<status>: <count>, ...},
                    "runs": <total runs for this job>,
                    "rows_affected_total": <sum rows_affected>,
                    "last_started_at": <ISO timestamp>,
                    "last_finished_at": <ISO timestamp or None>,
                },
                ...
            ],
            "totals": {
                "jobs": <distinct job count>,
                "runs": <total runs across all jobs>,
                "by_status": {<status>: <total count>, ...},
            },
            "generated_at": <ISO timestamp>,
        }
    """
    # ------------------------------------------------------------------
    # 1️⃣  Status counts per (job, status)
    # ------------------------------------------------------------------
    status_rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            func.count().label("cnt"),
        ).group_by(CadenceJobRun.job, CadenceJobRun.status)
    ).all()

    # Build a nested dict: {job: {status: count, ...}, ...}
    status_counts: Dict[str, Dict[str, int]] = {}
    for job, status, cnt in status_rows:
        status_counts.setdefault(job, {})[status] = int(cnt)

    # ------------------------------------------------------------------
    # 2️⃣  Totals per job (runs, rows_affected, timestamps)
    # ------------------------------------------------------------------
    totals_rows = db.execute(
        select(
            CadenceJobRun.job,
            func.count().label("runs"),
            func.coalesce(func.sum(CadenceJobRun.rows_affected), 0).label(
                "rows_affected_total"
            ),
            func.max(CadenceJobRun.started_at).label("last_started_at"),
            func.max(CadenceJobRun.finished_at).label("last_finished_at"),
        ).group_by(CadenceJobRun.job)
    ).all()

    jobs_list: List[Dict] = []
    overall_runs = 0
    overall_by_status: Dict[str, int] = {}

    for (
        job,
        runs,
        rows_affected_total,
        last_started_at,
        last_finished_at,
    ) in totals_rows:
        job_status_counts = status_counts.get(job, {})
        # accumulate overall status totals
        for st, ct in job_status_counts.items():
            overall_by_status[st] = overall_by_status.get(st, 0) + ct

        jobs_list.append(
            {
                "job": job,
                "status_counts": job_status_counts,
                "runs": int(runs),
                "rows_affected_total": int(rows_affected_total),
                "last_started_at": (
                    last_started_at.isoformat() if last_started_at else None
                ),
                "last_finished_at": (
                    last_finished_at.isoformat() if last_finished_at else None
                ),
            }
        )
        overall_runs += int(runs)

    result: Dict = {
        "jobs": jobs_list,
        "totals": {
            "jobs": len(jobs_list),
            "runs": overall_runs,
            "by_status": overall_by_status,
        },
        "generated_at": datetime.utcnow().isoformat(),
    }
    return result


# ----------------------------------------------------------------------
# Self‑test ------------------------------------------------------------
# ----------------------------------------------------------------------
if __name__ == "__main__":
    # The self‑test builds an in‑memory SQLite DB, seeds it with the
    # rows described in the acceptance criteria, runs the function and
    # validates the contract.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Create a temporary engine and bind the model metadata.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    CadenceJobRun.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine)
    db: Session = SessionLocal()

    now = datetime.utcnow()

    # Seed data ---------------------------------------------------------
    rows = [
        # job "scan"
        CadenceJobRun(
            job="scan",
            status="ok",
            started_at=now,
            finished_at=now,
            rows_affected=1,
            detail={},
        ),
        CadenceJobRun(
            job="scan",
            status="ok",
            started_at=now,
            finished_at=now,
            rows_affected=2,
            detail={},
        ),
        CadenceJobRun(
            job="scan",
            status="failed",
            started_at=now,
            finished_at=now,
            rows_affected=3,
            detail={},
        ),
        # extra row with rows_affected=5 (still job "scan")
        CadenceJobRun(
            job="scan",
            status="ok",
            started_at=now,
            finished_at=now,
            rows_affected=5,
            detail={},
        ),
        # job "score"
        CadenceJobRun(
            job="score",
            status="ok",
            started_at=now,
            finished_at=now,
            rows_affected=4,
            detail={},
        ),
        CadenceJobRun(
            job="score",
            status="ok",
            started_at=now,
            finished_at=now,
            rows_affected=6,
            detail={},
        ),
    ]

    db.add_all(rows)
    db.commit()

    # Execute the logic -------------------------------------------------
    out = cadence_job_status_breakdown(db)

    # Assertions --------------------------------------------------------
    assert out["totals"]["jobs"] == 2, "expected two distinct jobs"
    assert len(out["jobs"]) == 2, "expected two job entries"

    # Find the "scan" entry
    scan_entry = next(j for j in out["jobs"] if j["job"] == "scan")
    assert scan_entry["status_counts"] == {"ok": 3, "failed": 1}, "scan status counts mismatch"
    expected_scan_rows = 1 + 2 + 3 + 5  # sum of rows_affected for scan
    assert (
        scan_entry["rows_affected_total"] == expected_scan_rows
    ), "scan rows_affected_total mismatch"

    print("PASS")
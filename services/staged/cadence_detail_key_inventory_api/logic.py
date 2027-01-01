"""logic.py -- data/computation for cadence_detail_key_inventory_api.

Provides a pure function that inventories JSON keys present in the `detail`
column of `cadence_job_runs` rows, grouped by job name. Mirrors the exemplar
service pattern: real DB session, real ORM models, no stub data.
"""

from __future__ import annotations

from typing import Dict, List, Set, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def inventory_detail_keys(db: Session) -> Dict[str, Any]:
    """Return an inventory of detail keys per job.

    The result shape matches the contract test expectations:

    {
        "jobs": [
            {
                "job": str,
                "runs": int,
                "detail_keys": [str],
                "runs_without_detail": int,
                "avg_rows_affected": float,
            },
            ...
        ],
        "total_runs": int,
        "all_detail_keys": [str],
    }
    """
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.rows_affected,
            CadenceJobRun.detail,
        )
    ).all()

    total_runs = 0
    all_detail_keys: Set[str] = set()
    per_job: Dict[str, Dict[str, Any]] = {}

    for job, _status, rows_affected, detail in rows:
        total_runs += 1
        stats = per_job.setdefault(
            job,
            {
                "runs": 0,
                "detail_keys": set(),
                "runs_without_detail": 0,
                "rows_affected_sum": 0,
            },
        )
        stats["runs"] += 1
        stats["rows_affected_sum"] += rows_affected or 0

        if not detail:
            stats["runs_without_detail"] += 1
        else:
            if isinstance(detail, dict):
                keys = detail.keys()
                stats["detail_keys"].update(keys)
                all_detail_keys.update(keys)

    jobs_list: List[Dict[str, Any]] = []
    for job, stats in per_job.items():
        avg = (
            stats["rows_affected_sum"] / stats["runs"]
            if stats["runs"]
            else 0.0
        )
        jobs_list.append(
            {
                "job": job,
                "runs": stats["runs"],
                "detail_keys": sorted(stats["detail_keys"]),
                "runs_without_detail": stats["runs_without_detail"],
                "avg_rows_affected": avg,
            }
        )

    return {
        "jobs": sorted(jobs_list, key=lambda x: x["job"]),
        "total_runs": total_runs,
        "all_detail_keys": sorted(all_detail_keys),
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import datetime
    from fastapi import FastAPI, Depends
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base, CadenceJobRun

    # In‑memory SQLite DB (compatible with the real schema)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Seed six rows across two job names
    seed = [
        CadenceJobRun(
            id=1,
            job="jobA",
            status="ok",
            started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(),
            rows_affected=10,
            detail={"note": "x", "count": 3},
        ),
        CadenceJobRun(
            id=2,
            job="jobA",
            status="ok",
            started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(),
            rows_affected=5,
            detail=None,
        ),
        CadenceJobRun(
            id=3,
            job="jobA",
            status="fail",
            started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(),
            rows_affected=0,
            detail={},
        ),
        CadenceJobRun(
            id=4,
            job="jobB",
            status="ok",
            started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(),
            rows_affected=7,
            detail={"note": "y"},
        ),
        CadenceJobRun(
            id=5,
            job="jobB",
            status="ok",
            started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(),
            rows_affected=3,
            detail={"extra": "z"},
        ),
        CadenceJobRun(
            id=6,
            job="jobB",
            status="ok",
            started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(),
            rows_affected=2,
            detail=None,
        ),
    ]

    with SessionLocal() as s:
        s.add_all(seed)
        s.commit()

    app = FastAPI()

    @app.get("/api/cadence/detail-keys")
    def get_detail_keys(db: Session = Depends(get_session)):
        return inventory_detail_keys(db)

    # Override the real DB dependency with the in‑memory session factory
    app.dependency_overrides[get_session] = lambda: SessionLocal()

    client = TestClient(app)
    resp = client.get("/api/cadence/detail-keys")
    assert resp.status_code == 200
    data = resp.json()

    assert data["total_runs"] == 6
    assert len(data["jobs"]) == 2
    assert any(job["runs_without_detail"] >= 1 for job in data["jobs"])
    assert "note" in data["all_detail_keys"]
    for job in data["jobs"]:
        assert isinstance(job["avg_rows_affected"], float)
        assert job["avg_rows_affected"] >= 0.0

    print("PASS")
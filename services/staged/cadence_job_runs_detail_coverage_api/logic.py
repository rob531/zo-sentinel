"""Logic for cadence job detail coverage."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _has_detail(detail: Any) -> bool:
    """Return whether a detail value represents a populated JSON payload."""
    if detail is None:
        return False
    if isinstance(detail, str):
        return bool(detail.strip())
    if isinstance(detail, (dict, list, tuple, set)):
        return bool(detail)
    return True


def compute_detail_coverage(db_session: Session, limit: Optional[int] = 50) -> Dict[str, Any]:
    """Compute detail coverage for cadence job runs grouped by job name."""
    rows = db_session.execute(
        select(CadenceJobRun.job, CadenceJobRun.status, CadenceJobRun.detail)
    ).all()

    grouped: Dict[str, Dict[str, int]] = {}
    total = 0
    with_detail = 0

    for job, status, detail in rows:
        job_name = str(job)
        group = grouped.setdefault(job_name, {"runs": 0, "with_detail": 0})
        group["runs"] += 1
        total += 1
        if _has_detail(detail):
            group["with_detail"] += 1
            with_detail += 1

    jobs = [
        {
            "job": job_name,
            "runs": values["runs"],
            "with_detail": values["with_detail"],
        }
        for job_name, values in sorted(
            grouped.items(), key=lambda item: (-item[1]["runs"], item[0])
        )
    ]
    if limit is not None:
        jobs = jobs[: max(0, limit)]

    without_detail = total - with_detail
    coverage_pct = (with_detail / total * 100.0) if total else 0.0

    return {
        "total": total,
        "with_detail": with_detail,
        "without_detail": without_detail,
        "coverage_pct": coverage_pct,
        "jobs": jobs,
    }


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
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="job-a",
                status="success",
                started_at=datetime.utcnow(),
                detail={"records": 2},
            ),
            CadenceJobRun(
                id=2,
                job="job-a",
                status="success",
                started_at=datetime.utcnow(),
                detail=None,
            ),
            CadenceJobRun(
                id=3,
                job="job-b",
                status="success",
                started_at=datetime.utcnow(),
                detail={"records": 3},
            ),
            CadenceJobRun(
                id=4,
                job="job-b",
                status="success",
                started_at=datetime.utcnow(),
                detail=None,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()

    @that_app.get("/api/cadence/detail-coverage")
    def detail_coverage(db_session: Session = Depends(get_session)):
        return compute_detail_coverage(db_session)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/cadence/detail-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["with_detail"] == 2
    assert payload["without_detail"] == 2
    assert payload["coverage_pct"] == 50.0
    print("PASS")
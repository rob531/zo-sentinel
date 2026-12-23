"""logic.py -- data and computation for perspective snapshot cadence."""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveSnapshot


GAP_BUCKETS = (
    "same-day <24h",
    "1-3d",
    "3-7d",
    "7-30d",
    ">30d",
)


def _gap_bucket(hours: float) -> str:
    if hours < 24:
        return "same-day <24h"
    if hours < 72:
        return "1-3d"
    if hours < 168:
        return "3-7d"
    if hours < 720:
        return "7-30d"
    return ">30d"


def compute_snapshot_cadence(db: Session) -> Dict[str, Any]:
    """Compute snapshot counts, interval statistics, and gap histogram."""
    rows = db.execute(
        select(PerspectiveSnapshot).order_by(
            PerspectiveSnapshot.perspective_id,
            PerspectiveSnapshot.taken_at,
            PerspectiveSnapshot.id,
        )
    ).scalars().all()

    snapshots_by_perspective: Dict[str, List[PerspectiveSnapshot]] = {}
    for snapshot in rows:
        perspective_id = str(snapshot.perspective_id)
        snapshots_by_perspective.setdefault(perspective_id, []).append(snapshot)

    bucket_counts = {bucket: 0 for bucket in GAP_BUCKETS}
    perspectives: List[Dict[str, Any]] = []

    for perspective_id, snapshots in snapshots_by_perspective.items():
        gaps: List[float] = []
        previous_taken_at = None

        for snapshot in snapshots:
            taken_at = snapshot.taken_at
            if previous_taken_at is not None:
                gap = (taken_at - previous_taken_at).total_seconds() / 3600.0
                gaps.append(float(gap))
                bucket_counts[_gap_bucket(gap)] += 1
            previous_taken_at = taken_at

        if gaps:
            mean_gap = sum(gaps) / len(gaps)
            median_gap = float(median(gaps))
            min_gap = min(gaps)
            max_gap = max(gaps)
        else:
            mean_gap = 0.0
            median_gap = 0.0
            min_gap = 0.0
            max_gap = 0.0

        perspectives.append(
            {
                "perspective_id": perspective_id,
                "snapshots": len(snapshots),
                "mean_gap_hours": float(mean_gap),
                "median_gap_hours": median_gap,
                "min_gap_hours": float(min_gap),
                "max_gap_hours": float(max_gap),
            }
        )

    perspectives.sort(key=lambda item: (-item["snapshots"], item["perspective_id"]))

    return {
        "total_snapshots": len(rows),
        "perspectives": perspectives[:50],
        "gap_buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]} for bucket in GAP_BUCKETS
        ],
    }


# Compatibility names for callers that use a read-style function name.
get_snapshot_cadence = compute_snapshot_cadence
calculate_snapshot_cadence = compute_snapshot_cadence
build_snapshot_cadence = compute_snapshot_cadence
snapshot_cadence = compute_snapshot_cadence


router = APIRouter()


@router.get("/perspectives/snapshot-cadence")
def perspective_snapshot_cadence(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return compute_snapshot_cadence(db)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[PerspectiveSnapshot.__table__])
    TestingSession = sessionmaker(bind=engine)

    now = datetime(2024, 1, 1, 12, 0, 0)
    session = TestingSession()
    session.add_all(
        [
            PerspectiveSnapshot(id=1, perspective_id=1, taken_at=now),
            PerspectiveSnapshot(id=2, perspective_id=1, taken_at=now + timedelta(hours=24)),
            PerspectiveSnapshot(id=3, perspective_id=1, taken_at=now + timedelta(hours=48)),
            PerspectiveSnapshot(id=4, perspective_id=2, taken_at=now),
        ]
    )
    session.commit()
    session.close()

    that_app = FastAPI()
    that_app.include_router(router, prefix="/api")

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/perspectives/snapshot-cadence")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_snapshots"] == 4
        assert payload["perspectives"][0]["snapshots"] == 3
        assert payload["perspectives"][0]["mean_gap_hours"] == 24.0
        bucket_counts = {item["bucket"]: item["count"] for item in payload["gap_buckets"]}
        assert bucket_counts["same-day <24h"] == 0
        assert bucket_counts["1-3d"] == 2

    print("PASS")
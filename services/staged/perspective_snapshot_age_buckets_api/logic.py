from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Base, get_session
from app.models import Perspective, PerspectiveSnapshot


router = APIRouter()


BUCKET_LABELS = (
    "0-1d",
    "1-7d",
    "7-30d",
    "30-90d",
    "90-365d",
    ">365d",
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_days(taken_at: datetime, now: datetime) -> int:
    return max(0, (now - _as_utc(taken_at)).days)


def _bucket_for_age(age_days: int) -> str:
    if age_days <= 1:
        return "0-1d"
    if age_days <= 7:
        return "1-7d"
    if age_days <= 30:
        return "7-30d"
    if age_days <= 90:
        return "30-90d"
    if age_days <= 365:
        return "90-365d"
    return ">365d"


def compute_snapshot_age_buckets(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compute snapshot age distribution and the stalest perspectives."""
    if days < 1 or days > 3650:
        raise ValueError("days must be between 1 and 3650")

    now = datetime.now(timezone.utc)
    snapshot_rows = db.execute(
        select(
            PerspectiveSnapshot.id,
            PerspectiveSnapshot.perspective_id,
            PerspectiveSnapshot.taken_at,
            Perspective.name,
        )
        .select_from(PerspectiveSnapshot)
        .outerjoin(Perspective, Perspective.id == PerspectiveSnapshot.perspective_id)
    ).all()

    perspective_rows = db.execute(
        select(Perspective.id, Perspective.name)
    ).all()

    bucket_counts = {label: 0 for label in BUCKET_LABELS}
    bucket_perspectives: Dict[str, List[str]] = {label: [] for label in BUCKET_LABELS}
    snapshot_perspective_ids = set()
    most_recent: Dict[str, Dict[str, Any]] = {}

    for _, perspective_id, taken_at, name in snapshot_rows:
        snapshot_perspective_ids.add(perspective_id)
        age_days = _age_days(taken_at, now)
        bucket = _bucket_for_age(age_days)
        bucket_counts[bucket] += 1

        label = name if name is not None else perspective_id
        if label not in bucket_perspectives[bucket]:
            bucket_perspectives[bucket].append(label)

        current = most_recent.get(perspective_id)
        if current is None or _as_utc(taken_at) > _as_utc(current["last_snapshot_at"]):
            most_recent[perspective_id] = {
                "perspective_id": perspective_id,
                "name": name,
                "last_snapshot_at": taken_at,
                "age_days": age_days,
            }

    all_perspective_ids = {row[0] for row in perspective_rows}
    never_snapshotted_count = len(all_perspective_ids - snapshot_perspective_ids)

    stalest = sorted(
        most_recent.values(),
        key=lambda item: (item["age_days"], item["last_snapshot_at"]),
        reverse=True,
    )[:10]

    return {
        "days": days,
        "total_snapshots": len(snapshot_rows),
        "distinct_perspectives": len(snapshot_perspective_ids),
        "buckets": [
            {
                "bucket": label,
                "count": bucket_counts[label],
                "perspectives": bucket_perspectives[label],
            }
            for label in BUCKET_LABELS
        ],
        "stalest": stalest,
        "never_snapshotted_count": never_snapshotted_count,
    }


@router.get("/perspectives/snapshot-age")
def read_snapshot_age_buckets(
    days: int = Query(90, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return compute_snapshot_age_buckets(db, days)


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    now = datetime.utcnow()

    session.add_all(
        [
            Perspective(
                id="p1",
                created_by="u1",
                description="First perspective",
                facet_filters={},
                name="First",
                org_id="o1",
            ),
            Perspective(
                id="p2",
                created_by="u1",
                description="Second perspective",
                facet_filters={},
                name="Second",
                org_id="o1",
            ),
            Perspective(
                id="p3",
                created_by="u1",
                description="Third perspective",
                facet_filters={},
                name="Third",
                org_id="o1",
            ),
            PerspectiveSnapshot(
                id=1,
                perspective_id="p1",
                taken_at=now,
                membership={},
            ),
            PerspectiveSnapshot(
                id=2,
                perspective_id="p1",
                taken_at=now - __import__("datetime").timedelta(days=60),
                membership={},
            ),
            PerspectiveSnapshot(
                id=3,
                perspective_id="p2",
                taken_at=now - __import__("datetime").timedelta(days=3),
                membership={},
            ),
            PerspectiveSnapshot(
                id=4,
                perspective_id="p2",
                taken_at=now - __import__("datetime").timedelta(days=500),
                membership={},
            ),
        ]
    )
    session.commit()

    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")

    def override_get_session():
        yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/perspectives/snapshot-age")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_snapshots"] == 4
        assert payload["distinct_perspectives"] == 2
        assert payload["never_snapshotted_count"] == 1
        assert payload["buckets"][0]["bucket"] == "0-1d"
        assert payload["buckets"][0]["count"] == 1
        assert payload["stalest"]
        assert payload["stalest"][0]["age_days"] is not None

    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()
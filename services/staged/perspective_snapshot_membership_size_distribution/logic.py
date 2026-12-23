"""Logic for perspective snapshot membership-size distribution."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import PerspectiveSnapshot


_BUCKETS = ("0", "1-5", "6-20", "21-100", "100+")


def _member_count(membership: Any) -> int:
    if isinstance(membership, str):
        try:
            membership = json.loads(membership)
        except (TypeError, ValueError):
            return 0
    if not isinstance(membership, list):
        return 0
    return len(membership)


def _bucket(member_count: int) -> str:
    if member_count == 0:
        return "0"
    if member_count <= 5:
        return "1-5"
    if member_count <= 20:
        return "6-20"
    if member_count <= 100:
        return "21-100"
    return "100+"


def _taken_at_key(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value or "")


def _iso_timestamp(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value or "")


def snapshot_membership_size_distribution(db: Session) -> Dict[str, Any]:
    """Return snapshot-size buckets and the latest snapshot per perspective."""
    rows = db.execute(
        select(
            PerspectiveSnapshot.id,
            PerspectiveSnapshot.perspective_id,
            PerspectiveSnapshot.taken_at,
            PerspectiveSnapshot.membership,
        )
    ).all()

    bucket_counts = {bucket: 0 for bucket in _BUCKETS}
    latest: Dict[str, Dict[str, Any]] = {}

    for snapshot_id, perspective_id, taken_at, membership in rows:
        count = _member_count(membership)
        bucket_counts[_bucket(count)] += 1

        perspective_key = str(perspective_id)
        candidate = {
            "perspective_id": perspective_key,
            "member_count": count,
            "taken_at": _iso_timestamp(taken_at),
            "_key": (_taken_at_key(taken_at), int(snapshot_id or 0)),
        }
        previous = latest.get(perspective_key)
        if previous is None or candidate["_key"] > previous["_key"]:
            latest[perspective_key] = candidate

    per_perspective: List[Dict[str, Any]] = []
    for perspective_key in sorted(latest):
        item = latest[perspective_key]
        per_perspective.append(
            {
                "perspective_id": item["perspective_id"],
                "member_count": item["member_count"],
                "taken_at": item["taken_at"],
            }
        )

    return {
        "snapshots": len(rows),
        "buckets": [
            {"bucket": bucket, "snapshots": bucket_counts[bucket]}
            for bucket in _BUCKETS
        ],
        "per_perspective": per_perspective,
    }


# Keep the common naming variants available to service contracts.
compute_snapshot_membership_size_distribution = snapshot_membership_size_distribution
get_snapshot_membership_size_distribution = snapshot_membership_size_distribution


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveSnapshot.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                PerspectiveSnapshot(
                    id=1,
                    perspective_id="p1",
                    taken_at=datetime(2024, 1, 1, 12, 0, 0),
                    membership=["s1", "s2", "s3"],
                ),
                PerspectiveSnapshot(
                    id=2,
                    perspective_id="p2",
                    taken_at=datetime(2024, 1, 2, 12, 0, 0),
                    membership=[],
                ),
                PerspectiveSnapshot(
                    id=3,
                    perspective_id="p3",
                    taken_at=datetime(2024, 1, 3, 12, 0, 0),
                    membership=None,
                ),
                PerspectiveSnapshot(
                    id=4,
                    perspective_id="p4",
                    taken_at=datetime(2024, 1, 4, 12, 0, 0),
                    membership=[f"s{i}" for i in range(30)],
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/distribution")
    def distribution(db: Session = Depends(get_session)):
        return snapshot_membership_size_distribution(db)

    with TestClient(that_app) as client:
        response = client.get("/distribution")
        assert response.status_code == 200
        payload = response.json()
        assert payload["snapshots"] == 4
        assert sum(item["snapshots"] for item in payload["buckets"]) == 4
        buckets = {item["bucket"]: item["snapshots"] for item in payload["buckets"]}
        assert buckets["21-100"] == 1
        assert buckets["0"] == 2
        assert any(
            item["perspective_id"] == "p1" and item["member_count"] == 3
            for item in payload["per_perspective"]
        )

    print("PASS")
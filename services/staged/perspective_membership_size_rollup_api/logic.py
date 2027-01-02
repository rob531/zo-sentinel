"""logic.py -- perspective membership size rollup computation."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.db import Base, get_session
from app.models import PerspectiveSnapshot


BUCKET_LABELS = ("0", "1-5", "6-20", "21-100", "100+")


def _membership_size_expression(db: Session):
    """Build the portable JSON array-length expression for the active dialect."""
    dialect_name = db.get_bind().dialect.name

    if dialect_name == "postgresql":
        return func.coalesce(
            func.jsonb_array_length(
                cast(PerspectiveSnapshot.membership, JSONB)
            ),
            0,
        )

    return func.coalesce(
        func.json_array_length(PerspectiveSnapshot.membership),
        0,
    )


def compute_membership_size_rollup(db: Session) -> Dict[str, Any]:
    """Compute membership size buckets and aggregate statistics for snapshots."""
    size_expression = _membership_size_expression(db)
    rows = db.execute(
        select(size_expression)
        .select_from(PerspectiveSnapshot)
        .order_by(PerspectiveSnapshot.id)
    ).all()

    sizes = [int(row[0] or 0) for row in rows]
    counts = {label: 0 for label in BUCKET_LABELS}

    for size in sizes:
        if size == 0:
            counts["0"] += 1
        elif size <= 5:
            counts["1-5"] += 1
        elif size <= 20:
            counts["6-20"] += 1
        elif size <= 100:
            counts["21-100"] += 1
        else:
            counts["100+"] += 1

    snapshot_count = len(sizes)
    max_size = max(sizes) if sizes else 0
    avg_size = (sum(sizes) / snapshot_count) if snapshot_count else 0.0

    return {
        "buckets": [
            {"label": label, "count": counts[label]}
            for label in BUCKET_LABELS
        ],
        "max_size": max_size,
        "avg_size": avg_size,
        "snapshot_count": snapshot_count,
    }


membership_size_rollup = compute_membership_size_rollup
get_membership_size_rollup = compute_membership_size_rollup


def _run_self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db:
        db.add_all(
            [
                PerspectiveSnapshot(
                    id=1,
                    perspective_id=1,
                    membership=[],
                ),
                PerspectiveSnapshot(
                    id=2,
                    perspective_id=1,
                    membership=["server-1", "server-2", "server-3"],
                ),
                PerspectiveSnapshot(
                    id=3,
                    perspective_id=1,
                    membership=[f"server-{index}" for index in range(250)],
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with session_factory() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/perspectives/membership-sizes")
    def membership_sizes(db: Session = Depends(get_session)):
        return compute_membership_size_rollup(db)

    response = TestClient(that_app).get("/api/perspectives/membership-sizes")
    assert response.status_code == 200

    payload = response.json()
    assert payload["snapshot_count"] == 3

    buckets = {bucket["label"]: bucket["count"] for bucket in payload["buckets"]}
    assert buckets["0"] == 1
    assert buckets["1-5"] == 1
    assert buckets["6-20"] == 0
    assert buckets["21-100"] == 0
    assert buckets["100+"] == 1
    assert payload["max_size"] == 250
    assert abs(payload["avg_size"] - (253 / 3)) < 1e-9

    print("PASS")


if __name__ == "__main__":
    _run_self_test()
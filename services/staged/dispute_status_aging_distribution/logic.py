"""logic.py -- dispute status and aging computation over the real data layer."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_TERMINAL_STATUSES = {"RESOLVED", "REJECTED", "WITHDRAWN"}
_AGE_BUCKETS = ("0-7", "8-30", "31-90", "90+")


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _bucket_for_age(age_days: float) -> str:
    if age_days <= 7:
        return "0-7"
    if age_days <= 30:
        return "8-30"
    if age_days <= 90:
        return "31-90"
    return "90+"


def status_counts(db: Session) -> Dict[str, int]:
    """Return dispute counts grouped by status."""
    rows = db.execute(
        select(McpScoreDispute.status, McpScoreDispute.id)
    ).all()
    counts = Counter(row[0] or "unknown" for row in rows)
    return {key: int(counts[key]) for key in sorted(counts)}


def reason_category_counts(db: Session) -> Dict[str, int]:
    """Return dispute counts grouped by reason category."""
    rows = db.execute(
        select(McpScoreDispute.reason_category, McpScoreDispute.id)
    ).all()
    counts = Counter(row[0] or "unknown" for row in rows)
    return {key: int(counts[key]) for key in sorted(counts)}


def aging_profile(db: Session) -> Dict[str, Any]:
    """Return unresolved-dispute age buckets and aggregate age statistics."""
    rows = db.execute(
        select(McpScoreDispute.status, McpScoreDispute.created_at)
    ).all()
    now = datetime.now(timezone.utc)
    ages: List[float] = []

    for status, created_at in rows:
        if (status or "").upper() in _TERMINAL_STATUSES:
            continue
        if created_at is None:
            continue
        age = max(0.0, (now - _utc(created_at)).total_seconds() / 86400.0)
        ages.append(age)

    counts = Counter(_bucket_for_age(age) for age in ages)
    return {
        "aging_buckets": [
            {"bucket": bucket, "count": int(counts[bucket])}
            for bucket in _AGE_BUCKETS
        ],
        "mean_age_days": (sum(ages) / len(ages)) if ages else 0.0,
        "max_age_days": max(ages) if ages else 0.0,
    }


def status_aging_distribution(db: Session) -> Dict[str, Any]:
    """Return the complete dispute status, category, and aging profile."""
    statuses = status_counts(db)
    categories = reason_category_counts(db)
    aging = aging_profile(db)

    return {
        "total": sum(statuses.values()),
        "by_status": [
            {"status": status, "count": count}
            for status, count in statuses.items()
        ],
        "by_reason_category": [
            {"reason_category": category, "count": count}
            for category, count in categories.items()
        ],
        "aging_buckets": aging["aging_buckets"],
        "mean_age_days": aging["mean_age_days"],
        "max_age_days": aging["max_age_days"],
    }


get_status_aging_distribution = status_aging_distribution
get_dispute_status_aging_distribution = status_aging_distribution


def _self_test() -> None:
    from datetime import timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    disputes = [
        McpScoreDispute(
            server_id="self-test-server",
            submitted_by="self-test-user",
            proposed_overall_risk=0.5,
            explanation="self-test dispute",
            reason_category="accuracy",
            status="PENDING",
            created_at=now - timedelta(days=5),
        ),
        McpScoreDispute(
            server_id="self-test-server",
            submitted_by="self-test-user",
            proposed_overall_risk=0.5,
            explanation="self-test dispute",
            reason_category="accuracy",
            status="IN_REVIEW",
            created_at=now - timedelta(days=40),
        ),
        McpScoreDispute(
            server_id="self-test-server",
            submitted_by="self-test-user",
            proposed_overall_risk=0.5,
            explanation="self-test dispute",
            reason_category="accuracy",
            status="RESOLVED",
            created_at=now - timedelta(days=10),
            resolved_at=now - timedelta(days=2),
        ),
        McpScoreDispute(
            server_id="self-test-server",
            submitted_by="self-test-user",
            proposed_overall_risk=0.5,
            explanation="self-test dispute",
            reason_category="accuracy",
            status="REJECTED",
            created_at=now - timedelta(days=12),
            resolved_at=now - timedelta(days=1),
        ),
    ]

    with SessionLocal() as db:
        db.add_all(disputes)
        db.commit()

    local_app = FastAPI()

    @local_app.get("/api/disputes/status-aging")
    def read_status_aging(db: Session = __import__("fastapi").Depends(get_session)):
        return status_aging_distribution(db)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/disputes/status-aging")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        buckets = {item["bucket"]: item["count"] for item in payload["aging_buckets"]}
        assert buckets["0-7"] == 1
        assert buckets["31-90"] == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()
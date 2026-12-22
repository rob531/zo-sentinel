"""Data and computation layer for open dispute aging buckets."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


BUCKET_LABELS = ("0-7d", "8-30d", "31-90d", ">90d")


class AgingBucket(BaseModel):
    bucket: str
    count: int


class OpenAgingBucketsResponse(BaseModel):
    open_total: int
    buckets: List[AgingBucket]
    by_proposed_tier: Dict[str, int]


def parse_now(value: Optional[Union[str, datetime]] = None) -> datetime:
    """Parse an ISO 8601 timestamp, defaulting to the current UTC time."""
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        parsed = value
    else:
        normalized = value.strip()
        if normalized.endswith("Z") or normalized.endswith("z"):
            normalized = normalized[:-1] + "+00:00"
        parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def age_bucket(age_days: int) -> str:
    """Return the aging bucket label for a nonnegative age in days."""
    if age_days <= 7:
        return "0-7d"
    if age_days <= 30:
        return "8-30d"
    if age_days <= 90:
        return "31-90d"
    return ">90d"


def open_aging_buckets(
    db: Session,
    now: Optional[Union[str, datetime]] = None,
) -> Dict[str, Any]:
    """Compute open dispute aging buckets and proposed-risk counts."""
    current_time = parse_now(now)
    rows = db.execute(
        select(
            McpScoreDispute.created_at,
            McpScoreDispute.proposed_overall_risk,
        ).where(func.lower(McpScoreDispute.status) == "open")
    ).all()

    counts = {label: 0 for label in BUCKET_LABELS}
    tier_counts: Dict[str, int] = {}
    open_total = 0

    for created_at, proposed_overall_risk in rows:
        created_utc = created_at
        if created_utc.tzinfo is None:
            created_utc = created_utc.replace(tzinfo=timezone.utc)
        else:
            created_utc = created_utc.astimezone(timezone.utc)

        elapsed = current_time - created_utc
        age_days = max(0, int(elapsed.total_seconds() // 86400))
        counts[age_bucket(age_days)] += 1
        open_total += 1

        tier = str(proposed_overall_risk)
        tier_counts[tier] = tier_counts.get(tier, 0) + 1

    return {
        "open_total": open_total,
        "buckets": [
            {"bucket": label, "count": counts[label]}
            for label in BUCKET_LABELS
        ],
        "by_proposed_tier": tier_counts,
    }


def _run_self_test() -> None:
    from datetime import timedelta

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
    testing_session = sessionmaker(bind=engine)()

    current_time = datetime(2025, 1, 31, 12, 0, 0, tzinfo=timezone.utc)
    disputes = [
        McpScoreDispute(
            id=1,
            server_id=101,
            status="open",
            proposed_overall_risk="high",
            reason_category="risk_score",
            explanation="Known high-risk disagreement",
            submitted_by=201,
            created_at=current_time - timedelta(days=3),
        ),
        McpScoreDispute(
            id=2,
            server_id=102,
            status="OPEN",
            proposed_overall_risk="medium",
            reason_category="risk_score",
            explanation="Known medium-risk disagreement",
            submitted_by=201,
            created_at=current_time - timedelta(days=15),
        ),
        McpScoreDispute(
            id=3,
            server_id=103,
            status="open",
            proposed_overall_risk="critical",
            reason_category="risk_score",
            explanation="Known critical-risk disagreement",
            submitted_by=202,
            created_at=current_time - timedelta(days=100),
        ),
        McpScoreDispute(
            id=4,
            server_id=104,
            status="resolved",
            proposed_overall_risk="low",
            reason_category="risk_score",
            explanation="Resolved disagreement",
            submitted_by=202,
            created_at=current_time - timedelta(days=2),
            resolved_at=current_time - timedelta(days=1),
        ),
    ]
    testing_session.add_all(disputes)
    testing_session.commit()

    def override_get_session():
        try:
            yield testing_session
        finally:
            testing_session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get(
        "/api/disputes/open-aging-buckets",
        response_model=OpenAgingBucketsResponse,
    )
    def read_open_aging_buckets(
        now: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return open_aging_buckets(db, now)

    with TestClient(test_app) as client:
        response = client.get(
            "/api/disputes/open-aging-buckets",
            params={"now": current_time.isoformat()},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["open_total"] == 3
        assert payload["buckets"][0] == {"bucket": "0-7d", "count": 1}
        assert payload["by_proposed_tier"] == {
            "high": 1,
            "medium": 1,
            "critical": 1,
        }

    print("PASS")


if __name__ == "__main__":
    _run_self_test()
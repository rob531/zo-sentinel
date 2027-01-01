"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


UNRESOLVED_STATUSES = (
    "submitted",
    "open",
    "pending_review",
    "escalated",
)

AGEING_BUCKETS = (
    ("0-7d", 0, 7),
    ("8-30d", 8, 30),
    ("31-60d", 31, 60),
    ("61-90d", 61, 90),
    ("90+d", 91, None),
)


def _age_days(created_at: datetime, now: datetime) -> int:
    if created_at.tzinfo is not None and now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    elif created_at.tzinfo is None and now.tzinfo is not None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return max(0, (now - created_at).days)


def get_unresolved_ageing(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return unresolved score-dispute counts and ageing information."""
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(
            McpScoreDispute.status,
            McpScoreDispute.created_at,
            McpScoreDispute.server_id,
        ).where(
            McpScoreDispute.status.in_(UNRESOLVED_STATUSES),
            McpScoreDispute.resolved_at.is_(None),
        )
    ).all()

    status_counts: Counter[str] = Counter()
    server_counts: Counter[str] = Counter()
    bucket_counts: Counter[str] = Counter({name: 0 for name, _, _ in AGEING_BUCKETS})
    oldest_unresolved_days = 0

    for status, created_at, server_id in rows:
        status_counts[str(status)] += 1
        server_counts[str(server_id)] += 1

        if created_at is None:
            age = 0
        else:
            age = _age_days(created_at, now)

        oldest_unresolved_days = max(oldest_unresolved_days, age)
        for name, lower, upper in AGEING_BUCKETS:
            if age >= lower and (upper is None or age <= upper):
                bucket_counts[name] += 1
                break

    return {
        "unresolved": len(rows),
        "by_status": [
            {"status": status, "count": status_counts[status]}
            for status in sorted(status_counts)
        ],
        "ageing_buckets": [
            {"bucket": name, "count": bucket_counts[name]}
            for name, _, _ in AGEING_BUCKETS
        ],
        "oldest_unresolved_days": oldest_unresolved_days,
        "top_servers": [
            {"server_id": server_id, "count": count}
            for server_id, count in sorted(
                server_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ],
    }


unresolved_ageing = get_unresolved_ageing


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()

    @that_app.get("/api/disputes/unresolved-ageing")
    def unresolved_ageing_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_unresolved_ageing(db)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    McpScoreDispute.__table__.create(bind=engine)

    with session_factory() as session:
        that_app.dependency_overrides[get_session] = lambda: session

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add_all(
            [
                McpScoreDispute(
                    server_id="server-resolved",
                    status="open",
                    created_at=now - timedelta(days=5),
                    resolved_at=now - timedelta(days=1),
                    explanation="Resolved dispute",
                    proposed_overall_risk=0.5,
                    reason_category="test",
                    submitted_by="tester",
                ),
                McpScoreDispute(
                    server_id="server-recent",
                    status="submitted",
                    created_at=now - timedelta(days=3),
                    explanation="Recent unresolved dispute",
                    proposed_overall_risk=0.5,
                    reason_category="test",
                    submitted_by="tester",
                ),
                McpScoreDispute(
                    server_id="server-old",
                    status="open",
                    created_at=now - timedelta(days=40),
                    explanation="Old unresolved dispute",
                    proposed_overall_risk=0.5,
                    reason_category="test",
                    submitted_by="tester",
                ),
            ]
        )
        session.commit()

        with TestClient(that_app) as client:
            response = client.get("/api/disputes/unresolved-ageing")
            assert response.status_code == 200
            payload = response.json()
            assert payload["unresolved"] == 2
            assert sum(item["count"] for item in payload["ageing_buckets"]) == 2
            assert payload["oldest_unresolved_days"] >= 40

    print("PASS")
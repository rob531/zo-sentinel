"""logic.py -- dispute reason-category analytics over the real application data."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


class ReasonCategorySummary(BaseModel):
    reason_category: str
    total: int
    open: int
    resolved: int
    resolution_rate: float
    mean_days_to_resolve: Optional[float]


class ProposedRiskSummary(BaseModel):
    proposed_overall_risk: str
    count: int


class ReasonCategoryDistributionResponse(BaseModel):
    days: int
    total: int
    by_category: List[ReasonCategorySummary]
    by_proposed_risk: List[ProposedRiskSummary]


router = APIRouter(prefix="/api")


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def get_reason_category_distribution(
    db: Session, days: int = 90
) -> Dict[str, object]:
    """Return dispute counts and resolution metrics by category and risk."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(
            McpScoreDispute.reason_category,
            McpScoreDispute.proposed_overall_risk,
            McpScoreDispute.status,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
        .where(McpScoreDispute.created_at >= cutoff)
    ).all()

    category_totals: Counter[str] = Counter()
    category_statuses: Dict[str, Counter[str]] = {}
    category_resolution_days: Dict[str, List[float]] = {}
    risk_counts: Counter[str] = Counter()

    for reason_category, proposed_risk, status, created_at, resolved_at in rows:
        category = reason_category or "unknown"
        risk = proposed_risk or "unknown"
        status_value = status or "unknown"

        category_totals[category] += 1
        category_statuses.setdefault(category, Counter())[status_value] += 1
        risk_counts[risk] += 1

        if resolved_at is not None and created_at is not None:
            duration = _naive_utc(resolved_at) - _naive_utc(created_at)
            category_resolution_days.setdefault(category, []).append(
                duration.total_seconds() / 86400.0
            )

    by_category: List[ReasonCategorySummary] = []
    for category in sorted(category_totals):
        total = category_totals[category]
        statuses = category_statuses[category]
        resolved = statuses.get("resolved", 0)
        open_count = sum(
            count
            for status, count in statuses.items()
            if status not in ("resolved", "rejected", "closed")
        )
        durations = category_resolution_days.get(category, [])
        mean_days = (
            sum(durations) / len(durations) if durations else None
        )

        by_category.append(
            ReasonCategorySummary(
                reason_category=category,
                total=total,
                open=open_count,
                resolved=resolved,
                resolution_rate=(resolved / total) if total else 0.0,
                mean_days_to_resolve=mean_days,
            )
        )

    by_proposed_risk = [
        ProposedRiskSummary(proposed_overall_risk=risk, count=risk_counts[risk])
        for risk in sorted(risk_counts)
    ]

    return {
        "days": days,
        "total": len(rows),
        "by_category": by_category,
        "by_proposed_risk": by_proposed_risk,
    }


@router.get(
    "/disputes/reason-categories",
    response_model=ReasonCategoryDistributionResponse,
)
def dispute_reason_categories(
    days: int = Query(default=90, ge=0),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return get_reason_category_distribution(db, days)


def _self_test() -> None:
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
    TestingSession = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc)
    with TestingSession() as db:
        db.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id="test-server",
                    proposed_overall_risk="high",
                    reason_category="authentication",
                    explanation="test",
                    submitted_by="test-user",
                    status="open",
                    created_at=now,
                ),
                McpScoreDispute(
                    id=2,
                    server_id="test-server",
                    proposed_overall_risk="high",
                    reason_category="authentication",
                    explanation="test",
                    submitted_by="test-user",
                    status="resolved",
                    created_at=now,
                    resolved_at=now + timedelta(days=2),
                ),
                McpScoreDispute(
                    id=3,
                    server_id="test-server",
                    proposed_overall_risk="medium",
                    reason_category="authorization",
                    explanation="test",
                    submitted_by="test-user",
                    status="open",
                    created_at=now,
                ),
                McpScoreDispute(
                    id=4,
                    server_id="test-server",
                    proposed_overall_risk="medium",
                    reason_category="authorization",
                    explanation="test",
                    submitted_by="test-user",
                    status="resolved",
                    created_at=now,
                    resolved_at=now + timedelta(days=4),
                ),
                McpScoreDispute(
                    id=5,
                    server_id="test-server",
                    proposed_overall_risk="low",
                    reason_category="authentication",
                    explanation="test",
                    submitted_by="test-user",
                    status="open",
                    created_at=now,
                ),
            ]
        )
        db.commit()

        def override_get_session():
            yield db

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = override_get_session

        response = TestClient(test_app).get("/api/disputes/reason-categories")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 5
        assert sum(item["total"] for item in payload["by_category"]) == 5
        assert all(
            0 <= item["resolution_rate"] <= 1
            for item in payload["by_category"]
        )

    print("PASS")


if __name__ == "__main__":
    _self_test()
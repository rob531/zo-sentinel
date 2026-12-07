"""Reason/tier dispute breakdown over the real application data layer."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


class ReasonCount(BaseModel):
    reason_category: str
    count: int
    open_count: int
    resolved_count: int


class TierCount(BaseModel):
    risk_tier: str
    count: int
    avg_age_days: float


class ReasonTierBreakdown(BaseModel):
    total: int
    by_reason: List[ReasonCount]
    by_tier: List[TierCount]
    top_categories: List[str]


router = APIRouter(prefix="/api")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_reason_tier_breakdown(db: Session) -> Dict[str, object]:
    """Return dispute counts by reason and current server risk tier."""
    rows = db.execute(
        select(
            McpScoreDispute.reason_category,
            McpScoreDispute.status,
            McpScoreDispute.created_at,
            McpServerRegistry.risk_tier,
        )
        .select_from(McpScoreDispute)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
    ).all()

    now = datetime.now(timezone.utc)
    reason_counts: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"count": 0, "open_count": 0, "resolved_count": 0}
    )
    tier_counts: Dict[str, Dict[str, object]] = defaultdict(
        lambda: {"count": 0, "age_days": 0.0}
    )

    for reason_category, status, created_at, risk_tier in rows:
        reason = reason_category or "unknown"
        tier = risk_tier or "unknown"
        reason_counts[reason]["count"] += 1
        if status in ("open", "submitted"):
            reason_counts[reason]["open_count"] += 1
        if status == "resolved":
            reason_counts[reason]["resolved_count"] += 1

        tier_counts[tier]["count"] += 1
        if created_at is not None:
            age_days = max(
                0.0,
                (now - _as_utc(created_at)).total_seconds() / 86400.0,
            )
            tier_counts[tier]["age_days"] += age_days

    by_reason = [
        {
            "reason_category": reason,
            "count": values["count"],
            "open_count": values["open_count"],
            "resolved_count": values["resolved_count"],
        }
        for reason, values in reason_counts.items()
    ]
    by_reason.sort(key=lambda item: (-item["count"], item["reason_category"]))

    by_tier = [
        {
            "risk_tier": tier,
            "count": values["count"],
            "avg_age_days": round(values["age_days"] / values["count"], 2),
        }
        for tier, values in tier_counts.items()
    ]
    by_tier.sort(key=lambda item: item["risk_tier"])

    return {
        "total": len(rows),
        "by_reason": by_reason,
        "by_tier": by_tier,
        "top_categories": [item["reason_category"] for item in by_reason],
    }


# Keep a descriptive alias for callers that use the service name as the
# function name.
reason_tier_breakdown = get_reason_tier_breakdown


@router.get(
    "/disputes/reason-tier-breakdown",
    response_model=ReasonTierBreakdown,
)
def reason_tier_breakdown_endpoint(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return get_reason_tier_breakdown(db)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine, checkfirst=True)
    McpScoreDispute.__table__.create(engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    try:
        db.add_all(
            [
                McpServerRegistry(server_id="srv-a", risk_tier="high"),
                McpServerRegistry(server_id="srv-b", risk_tier="low"),
            ]
        )
        db.flush()
        created = datetime.now(timezone.utc) - timedelta(days=2)
        db.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id="srv-a",
                    reason_category="fraud",
                    status="open",
                    proposed_overall_risk=0.9,
                    explanation="test",
                    submitted_by="test",
                    created_at=created,
                ),
                McpScoreDispute(
                    id=2,
                    server_id="srv-b",
                    reason_category="spam",
                    status="submitted",
                    proposed_overall_risk=0.2,
                    explanation="test",
                    submitted_by="test",
                    created_at=created,
                ),
                McpScoreDispute(
                    id=3,
                    server_id="srv-a",
                    reason_category="fraud",
                    status="resolved",
                    proposed_overall_risk=0.8,
                    explanation="test",
                    submitted_by="test",
                    created_at=created,
                ),
                McpScoreDispute(
                    id=4,
                    server_id="srv-b",
                    reason_category="spam",
                    status="resolved",
                    proposed_overall_risk=0.1,
                    explanation="test",
                    submitted_by="test",
                    created_at=created,
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            yield db

        test_app.dependency_overrides[get_session] = override_get_session
        from fastapi.testclient import TestClient

        response = TestClient(test_app).get(
            "/api/disputes/reason-tier-breakdown"
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        by_reason = {
            item["reason_category"]: item["count"]
            for item in payload["by_reason"]
        }
        assert by_reason == {"fraud": 2, "spam": 2}
        print("PASS")
    finally:
        db.close()
        engine.dispose()
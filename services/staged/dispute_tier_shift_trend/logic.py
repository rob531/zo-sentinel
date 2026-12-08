"""logic.py -- dispute tier-shift trend computation over the real app data layer."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _day(value: Optional[datetime]) -> Optional[date]:
    value = _as_utc(value)
    return value.date() if value is not None else None


def _status(value: Optional[str]) -> str:
    return (value or "").strip().upper()


def _tier(value: Optional[str]) -> str:
    return value or "unknown"


def _load_disputes(db: Session) -> List[Tuple[McpScoreDispute, Optional[McpServerRegistry]]]:
    """Load disputes together with their registry server, if one is registered."""
    rows = db.execute(
        select(McpScoreDispute, McpServerRegistry)
        .outerjoin(
            McpServerRegistry,
            McpScoreDispute.server_id == McpServerRegistry.server_id,
        )
    ).all()
    return [(dispute, server) for dispute, server in rows]


def _empty_backlog() -> Dict[str, Any]:
    return {"open": 0, "resolved": 0, "total": 0, "avg_resolution_hours": 0.0}


def get_dispute_backlog(db: Session) -> Dict[str, Any]:
    """Return current dispute counts and average resolution time in hours."""
    rows = _load_disputes(db)
    open_count = 0
    resolved_count = 0
    resolution_hours: List[float] = []

    for dispute, _server in rows:
        status = _status(dispute.status)
        if status == "OPEN":
            open_count += 1
        elif status == "RESOLVED":
            resolved_count += 1

        created = _as_utc(dispute.created_at)
        resolved = _as_utc(dispute.resolved_at)
        if status == "RESOLVED" and created is not None and resolved is not None:
            resolution_hours.append(max(0.0, (resolved - created).total_seconds() / 3600.0))

    return {
        "open": open_count,
        "resolved": resolved_count,
        "total": len(rows),
        "avg_resolution_hours": (
            sum(resolution_hours) / len(resolution_hours) if resolution_hours else 0.0
        ),
    }


def get_tier_shift_trend(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compute dispute category, proposed-tier, daily activity, and backlog data.

    The daily series contains the union of dates on which a dispute was submitted
    and dates on which a dispute was resolved during the requested window.
    """
    days = max(1, min(365, int(days)))
    cutoff = _utc_now() - timedelta(days=days)
    rows = _load_disputes(db)

    submitted_in_window: List[McpScoreDispute] = []
    category_stats: Dict[str, Dict[str, int]] = {}
    tier_counts: Dict[str, int] = {}
    submitted_by_date: Dict[date, int] = {}
    resolved_by_date: Dict[date, int] = {}

    for dispute, _server in rows:
        created = _as_utc(dispute.created_at)
        resolved = _as_utc(dispute.resolved_at)
        created_day = _day(dispute.created_at)
        resolved_day = _day(dispute.resolved_at)
        status = _status(dispute.status)

        if created is not None and created >= cutoff:
            submitted_in_window.append(dispute)

            category = dispute.reason_category or "unknown"
            if category not in category_stats:
                category_stats[category] = {"count": 0, "open": 0, "resolved": 0}
            category_stats[category]["count"] += 1
            if status == "OPEN":
                category_stats[category]["open"] += 1
            elif status == "RESOLVED":
                category_stats[category]["resolved"] += 1

            tier = _tier(dispute.proposed_overall_risk)
            tier_counts[tier] = tier_counts.get(tier, 0) + 1

            if created_day is not None:
                submitted_by_date[created_day] = submitted_by_date.get(created_day, 0) + 1

        if resolved is not None and resolved >= cutoff and resolved_day is not None:
            resolved_by_date[resolved_day] = resolved_by_date.get(resolved_day, 0) + 1

    all_days = sorted(set(submitted_by_date) | set(resolved_by_date))
    series = [
        {
            "date": day.isoformat(),
            "submitted": submitted_by_date.get(day, 0),
            "resolved": resolved_by_date.get(day, 0),
        }
        for day in all_days
    ]

    by_reason_category = [
        {
            "reason_category": category,
            "count": values["count"],
            "open": values["open"],
            "resolved": values["resolved"],
        }
        for category, values in sorted(category_stats.items())
    ]
    by_proposed_tier = [
        {"tier": tier, "count": count}
        for tier, count in sorted(tier_counts.items())
    ]

    return {
        "days": days,
        "by_reason_category": by_reason_category,
        "by_proposed_tier": by_proposed_tier,
        "series": series,
        "backlog": get_dispute_backlog(db),
    }


# Compatibility aliases for routers and callers using the shorter service names.
tier_shift_trend = get_tier_shift_trend
get_backlog = get_dispute_backlog
get_dispute_trend = get_tier_shift_trend


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine)
    McpServerRegistry.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = _utc_now()
    day_one = now - timedelta(days=2)
    day_two = now - timedelta(days=1)

    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="server-a", name="Server A", risk_tier="HIGH"),
                McpServerRegistry(server_id="server-b", name="Server B", risk_tier="LOW"),
                McpScoreDispute(
                    server_id="server-a",
                    submitted_by="analyst-a",
                    proposed_overall_risk="HIGH",
                    reason_category="network",
                    explanation="Unexpected network exposure",
                    status="OPEN",
                    created_at=day_one,
                ),
                McpScoreDispute(
                    server_id="server-b",
                    submitted_by="analyst-b",
                    proposed_overall_risk="LOW",
                    reason_category="configuration",
                    explanation="Overly permissive configuration",
                    status="RESOLVED",
                    created_at=day_one,
                    resolved_at=day_two,
                ),
                McpScoreDispute(
                    server_id="server-a",
                    submitted_by="analyst-c",
                    proposed_overall_risk="MEDIUM",
                    reason_category="auth",
                    explanation="Authentication finding was rejected",
                    status="REJECTED",
                    created_at=day_two,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/disputes/tier-shift-trend")
    def tier_shift_trend_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ):
        return get_tier_shift_trend(db, days)

    @test_app.get("/api/disputes/backlog")
    def backlog_endpoint(db: Session = Depends(get_session)):
        return get_dispute_backlog(db)

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/tier-shift-trend?days=30")
        assert response.status_code == 200
        payload = response.json()
        assert payload["backlog"]["open"] == 1
        assert any(
            item["reason_category"] == "auth" and item["count"] == 1
            for item in payload["by_reason_category"]
        )
        assert len(payload["series"]) == 2

        backlog_response = client.get("/api/disputes/backlog")
        assert backlog_response.status_code == 200
        assert backlog_response.json()["open"] == 1

    print("PASS")
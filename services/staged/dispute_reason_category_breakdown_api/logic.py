"""Data and computation layer for the dispute reason-category breakdown API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def get_dispute_reason_category_breakdown(db: Session) -> Dict[str, Any]:
    """Summarize score-dispute workload, categories, and resolution latency."""
    rows = db.execute(
        select(
            McpScoreDispute.id,
            McpScoreDispute.server_id,
            McpScoreDispute.status,
            McpScoreDispute.reason_category,
            McpScoreDispute.proposed_overall_risk,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()

    status_counts: Dict[str, int] = {}
    category_counts: Dict[str, int] = {}
    category_open_counts: Dict[str, int] = {}
    category_tiers: Dict[str, set[str]] = {}
    resolution_hours: List[float] = []

    for (
        _dispute_id,
        _server_id,
        status,
        reason_category,
        proposed_overall_risk,
        created_at,
        resolved_at,
    ) in rows:
        status_label = str(status) if status is not None else "unknown"
        category_label = (
            str(reason_category) if reason_category is not None else "unknown"
        )

        status_counts[status_label] = status_counts.get(status_label, 0) + 1
        category_counts[category_label] = category_counts.get(category_label, 0) + 1

        if resolved_at is None:
            category_open_counts[category_label] = (
                category_open_counts.get(category_label, 0) + 1
            )
        elif isinstance(created_at, datetime):
            elapsed = resolved_at - created_at
            resolution_hours.append(elapsed.total_seconds() / 3600.0)

        if proposed_overall_risk is not None:
            category_tiers.setdefault(category_label, set()).add(
                str(proposed_overall_risk)
            )

    status_totals = [
        {"status": status, "count": count}
        for status, count in sorted(status_counts.items())
    ]
    categories = [
        {
            "reason_category": category,
            "count": category_counts[category],
            "open_count": category_open_counts.get(category, 0),
            "proposed_tiers": sorted(category_tiers.get(category, set())),
        }
        for category in sorted(category_counts)
    ]

    if resolution_hours:
        resolution_summary = {
            "min": float(min(resolution_hours)),
            "max": float(max(resolution_hours)),
            "avg": float(sum(resolution_hours) / len(resolution_hours)),
        }
    else:
        resolution_summary = {"min": 0.0, "max": 0.0, "avg": 0.0}

    return {
        "status_totals": status_totals,
        "categories": categories,
        "resolution_hours": resolution_summary,
        "total": len(rows),
    }


get_reason_breakdown = get_dispute_reason_category_breakdown
get_reason_category_breakdown = get_dispute_reason_category_breakdown
get_dispute_breakdown = get_dispute_reason_category_breakdown
get_breakdown = get_dispute_reason_category_breakdown
build_reason_breakdown = get_dispute_reason_category_breakdown
build_dispute_breakdown = get_dispute_reason_category_breakdown
build_breakdown = get_dispute_reason_category_breakdown
compute_dispute_breakdown = get_dispute_reason_category_breakdown


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpScoreDispute(
                    server_id=1,
                    status="open",
                    reason_category="scoring_error",
                    proposed_overall_risk="high",
                    submitted_by=1,
                    explanation="First open dispute",
                    created_at=datetime(2025, 1, 1, 0, 0, 0),
                    resolved_at=None,
                ),
                McpScoreDispute(
                    server_id=1,
                    status="in_review",
                    reason_category="missing_evidence",
                    proposed_overall_risk="medium",
                    submitted_by=1,
                    explanation="Second open dispute",
                    created_at=datetime(2025, 1, 2, 0, 0, 0),
                    resolved_at=None,
                ),
                McpScoreDispute(
                    server_id=1,
                    status="resolved",
                    reason_category="scoring_error",
                    proposed_overall_risk="low",
                    submitted_by=1,
                    explanation="Resolved dispute",
                    created_at=datetime(2025, 1, 1, 0, 0, 0),
                    resolved_at=datetime(2025, 1, 3, 0, 0, 0),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/disputes/reason-breakdown")
    def reason_breakdown(session: Session = Depends(get_session)):
        return get_dispute_reason_category_breakdown(session)

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/disputes/reason-breakdown")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert sum(item["count"] for item in payload["status_totals"]) == 3
    assert payload["resolution_hours"]["avg"] == 48.0
    print("PASS")
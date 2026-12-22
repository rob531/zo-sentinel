"""logic.py -- dispute resolution latency distribution service logic."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_RESOLVED_STATUSES = {"resolved", "closed", "complete", "completed"}

_LATENCY_BANDS = (
    ("0-24h", 0, 24),
    ("24-72h", 24, 72),
    ("3-7d", 72, 168),
    ("7-30d", 168, 720),
    ("30d+", 720, None),
)


def _is_resolved(status: Any) -> bool:
    return str(status or "").strip().lower() in _RESOLVED_STATUSES


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return None


def _hours_between(created_at: Any, resolved_at: Any) -> float | None:
    created = _as_datetime(created_at)
    resolved = _as_datetime(resolved_at)
    if created is None or resolved is None:
        return None

    if created.tzinfo is not None and resolved.tzinfo is None:
        resolved = resolved.replace(tzinfo=created.tzinfo)
    elif created.tzinfo is None and resolved.tzinfo is not None:
        created = created.replace(tzinfo=resolved.tzinfo)

    hours = (resolved - created).total_seconds() / 3600.0
    return max(0.0, hours)


def _band_for_hours(hours: float) -> str | None:
    for name, lower, upper in _LATENCY_BANDS:
        if hours >= lower and (upper is None or hours < upper):
            return name
    return "30d+"


def dispute_resolution_latency_distribution(db: Session) -> Dict[str, Any]:
    """Compute resolution latency bands and unresolved dispute counts."""
    disputes = db.execute(select(McpScoreDispute)).scalars().all()

    latency_counts = {name: 0 for name, _, _ in _LATENCY_BANDS}
    unresolved_by_reason: Dict[str, int] = {}
    unresolved_count = 0
    resolved_count = 0
    resolved_without_admin_note = 0

    for dispute in disputes:
        if _is_resolved(dispute.status):
            resolved_count += 1
            if not dispute.admin_note or not str(dispute.admin_note).strip():
                resolved_without_admin_note += 1

            hours = _hours_between(dispute.created_at, dispute.resolved_at)
            if hours is not None:
                band = _band_for_hours(hours)
                if band is not None:
                    latency_counts[band] += 1
        else:
            unresolved_count += 1
            reason = dispute.reason_category or "unknown"
            unresolved_by_reason[reason] = unresolved_by_reason.get(reason, 0) + 1

    latency_bands: List[Dict[str, Any]] = [
        {"band": name, "count": latency_counts[name]} for name, _, _ in _LATENCY_BANDS
    ]
    reason_counts: List[Dict[str, Any]] = [
        {"reason_category": reason, "count": count}
        for reason, count in sorted(unresolved_by_reason.items())
    ]

    return {
        "unresolved_count": unresolved_count,
        "resolved_count": resolved_count,
        "resolved_without_admin_note": resolved_without_admin_note,
        "latency_bands": latency_bands,
        "unresolved_by_reason": reason_counts,
    }


compute_dispute_resolution_latency_distribution = dispute_resolution_latency_distribution
get_dispute_resolution_latency_distribution = dispute_resolution_latency_distribution


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/disputes/resolution-latency")
    def resolution_latency():
        return dispute_resolution_latency_distribution(
            next(override_get_session())
        )

    with TestingSession() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpScoreDispute(
                    id=101,
                    server_id=1,
                    submitted_by=1,
                    status="resolved",
                    explanation="resolved dispute",
                    proposed_overall_risk=0.5,
                    reason_category="quality",
                    created_at=now - timedelta(hours=2),
                    resolved_at=now,
                    admin_note="handled",
                ),
                McpScoreDispute(
                    id=102,
                    server_id=1,
                    submitted_by=1,
                    status="resolved",
                    explanation="resolved dispute",
                    proposed_overall_risk=0.5,
                    reason_category="quality",
                    created_at=now - timedelta(days=5),
                    resolved_at=now,
                    admin_note=None,
                ),
                McpScoreDispute(
                    id=103,
                    server_id=1,
                    submitted_by=1,
                    status="open",
                    explanation="unresolved dispute",
                    proposed_overall_risk=0.5,
                    reason_category="billing",
                    created_at=now,
                    resolved_at=None,
                    admin_note=None,
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/disputes/resolution-latency")
    assert response.status_code == 200
    payload = response.json()
    assert payload["resolved_count"] == 2
    assert payload["latency_bands"][0]["count"] == 1
    assert payload["latency_bands"][2]["count"] == 1
    print("PASS")
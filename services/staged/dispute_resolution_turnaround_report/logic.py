"""Data and computation layer for the dispute resolution turnaround report."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


class OpenDisputeMetrics(BaseModel):
    count: int
    median_age_hours: Optional[float] = None
    max_age_hours: Optional[float] = None


class ResolvedDisputeMetrics(BaseModel):
    count: int
    median_turnaround_hours: Optional[float] = None
    p90_turnaround_hours: Optional[float] = None


class ReasonCategoryMetrics(BaseModel):
    reason_category: str
    count: int
    median_turnaround_hours: Optional[float] = None


class DisputeResolutionTurnaroundReport(BaseModel):
    open: OpenDisputeMetrics
    resolved: ResolvedDisputeMetrics
    by_reason_category: List[ReasonCategoryMetrics] = Field(default_factory=list)
    generated_at: str


TurnaroundReport = DisputeResolutionTurnaroundReport
DisputeTurnaroundReport = DisputeResolutionTurnaroundReport


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _percentile(values: List[float], percentile: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def _is_resolved(status: Optional[str], resolved_at: Optional[datetime]) -> bool:
    if resolved_at is not None:
        return True
    normalized = (status or "").strip().upper()
    return normalized in {"RESOLVED", "CLOSED", "COMPLETED", "APPROVED", "REJECTED"}


def build_report(
    db: Session,
    status: str = "ALL",
    days: int = 90,
) -> DisputeResolutionTurnaroundReport:
    """Build the dispute turnaround report from the authoritative dispute table."""
    generated_at = datetime.now(timezone.utc)
    cutoff = generated_at - timedelta(days=max(0, int(days)))

    rows = db.execute(
        select(
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
            McpScoreDispute.status,
            McpScoreDispute.reason_category,
        )
    ).all()

    requested_status = (status or "ALL").strip()
    selected = []
    for created_at, resolved_at, row_status, reason_category in rows:
        if created_at is None:
            continue
        created_at_utc = _as_utc(created_at)
        if created_at_utc < cutoff:
            continue
        if requested_status.upper() != "ALL":
            if (row_status or "").strip().upper() != requested_status.upper():
                continue
        selected.append((created_at_utc, resolved_at, row_status, reason_category))

    open_ages: List[float] = []
    resolved_turnarounds: List[float] = []
    reason_turnarounds: Dict[str, List[float]] = {}

    for created_at, resolved_at, row_status, reason_category in selected:
        if _is_resolved(row_status, resolved_at):
            if resolved_at is None:
                continue
            resolved_at_utc = _as_utc(resolved_at)
            turnaround = max(
                0.0,
                (resolved_at_utc - created_at).total_seconds() / 3600.0,
            )
            resolved_turnarounds.append(turnaround)
            category = reason_category or "unknown"
            reason_turnarounds.setdefault(category, []).append(turnaround)
        else:
            age = max(0.0, (generated_at - created_at).total_seconds() / 3600.0)
            open_ages.append(age)

    by_reason_category = [
        ReasonCategoryMetrics(
            reason_category=category,
            count=len(values),
            median_turnaround_hours=float(median(values)) if values else None,
        )
        for category, values in sorted(reason_turnarounds.items())
    ]

    return DisputeResolutionTurnaroundReport(
        open=OpenDisputeMetrics(
            count=len(open_ages),
            median_age_hours=float(median(open_ages)) if open_ages else None,
            max_age_hours=max(open_ages) if open_ages else None,
        ),
        resolved=ResolvedDisputeMetrics(
            count=len(resolved_turnarounds),
            median_turnaround_hours=(
                float(median(resolved_turnarounds)) if resolved_turnarounds else None
            ),
            p90_turnaround_hours=_percentile(resolved_turnarounds, 0.90),
        ),
        by_reason_category=by_reason_category,
        generated_at=generated_at.isoformat(),
    )


def get_turnaround_report(
    db: Session,
    status: str = "ALL",
    days: int = 90,
) -> DisputeResolutionTurnaroundReport:
    return build_report(db, status=status, days=days)


def compute_report(
    db: Session,
    status: str = "ALL",
    days: int = 90,
) -> DisputeResolutionTurnaroundReport:
    return build_report(db, status=status, days=days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    test_db = TestSession()

    now = datetime.now(timezone.utc)
    test_db.add_all(
        [
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.1,
                explanation="open one",
                reason_category="false_positive",
                status="OPEN",
                created_at=now - timedelta(hours=3),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.2,
                explanation="open two",
                reason_category="misconfiguration",
                status="OPEN",
                created_at=now - timedelta(hours=5),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.3,
                explanation="open three",
                reason_category="other",
                status="OPEN",
                created_at=now - timedelta(hours=7),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.4,
                explanation="resolved one",
                reason_category="false_positive",
                status="RESOLVED",
                created_at=now - timedelta(hours=10),
                resolved_at=now - timedelta(hours=8),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.5,
                explanation="resolved two",
                reason_category="false_positive",
                status="RESOLVED",
                created_at=now - timedelta(hours=20),
                resolved_at=now - timedelta(hours=16),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.6,
                explanation="resolved three",
                reason_category="misconfiguration",
                status="RESOLVED",
                created_at=now - timedelta(hours=30),
                resolved_at=now - timedelta(hours=26),
            ),
        ]
    )
    test_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/disputes/turnaround")
    def turnaround_endpoint(
        status: str = "ALL",
        days: int = 90,
        db: Session = Depends(get_session),
    ):
        return build_report(db, status=status, days=days)

    that_app.dependency_overrides[get_session] = lambda: test_db
    report = build_report(test_db)
    assert report.open.count == 3
    assert report.resolved.count == 3
    assert len(report.by_reason_category) == 2
    assert report.resolved.median_turnaround_hours is not None
    test_db.close()
    test_engine.dispose()
    print("PASS")
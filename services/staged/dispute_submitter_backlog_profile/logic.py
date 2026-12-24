"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the application's authoritative dispute and server-registry tables through
app.db and app.models. The self-test uses only a local SQLite override.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


_OPEN_STATUSES = ("resolved", "rejected", "withdrawn")


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_days(value: Optional[datetime], now: datetime) -> Optional[float]:
    value = _as_utc(value)
    if value is None:
        return None
    return max(0.0, (now - value).total_seconds() / 86400.0)


def _median(values: List[float]) -> Optional[float]:
    if not values:
        return None
    values = sorted(values)
    middle = len(values) // 2
    if len(values) % 2:
        return round(values[middle], 6)
    return round((values[middle - 1] + values[middle]) / 2.0, 6)


def get_submitter_backlog(db: Session) -> Dict[str, Any]:
    """Return open-dispute backlog metrics grouped by submitter and tier."""
    now = datetime.now(timezone.utc)

    status_rows = db.execute(
        select(McpScoreDispute.status, func.count())
        .group_by(McpScoreDispute.status)
    ).all()
    status_counts: Dict[str, int] = {}
    for status, count in status_rows:
        status_counts[status or "unknown"] = int(count)

    tier_rows = db.execute(
        select(McpScoreDispute.proposed_overall_risk, func.count())
        .group_by(McpScoreDispute.proposed_overall_risk)
    ).all()
    by_proposed_tier: Dict[str, int] = {}
    for tier, count in tier_rows:
        by_proposed_tier[tier or "unknown"] = int(count)

    all_disputes = db.execute(
        select(
            McpScoreDispute.submitted_by,
            McpScoreDispute.server_id,
            McpScoreDispute.proposed_overall_risk,
            McpScoreDispute.status,
            McpScoreDispute.created_at,
        )
    ).all()

    open_rows = db.execute(
        select(
            McpScoreDispute.submitted_by,
            McpScoreDispute.server_id,
            McpScoreDispute.proposed_overall_risk,
            McpScoreDispute.created_at,
            McpServerRegistry.risk_tier,
        )
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
        .where(~McpScoreDispute.status.in_(_OPEN_STATUSES))
    ).all()

    total_by_submitter: Dict[str, int] = {}
    for submitted_by, _server_id, _proposed_tier, _status, _created_at in all_disputes:
        key = submitted_by or "unknown"
        total_by_submitter[key] = total_by_submitter.get(key, 0) + 1

    open_by_submitter: Dict[str, List[Tuple[Any, ...]]] = {}
    for submitted_by, server_id, proposed_tier, created_at, current_tier in open_rows:
        key = submitted_by or "unknown"
        open_by_submitter.setdefault(key, []).append(
            (server_id, proposed_tier, created_at, current_tier)
        )

    submitters: List[Dict[str, Any]] = []
    for submitted_by in sorted(total_by_submitter):
        rows = open_by_submitter.get(submitted_by, [])
        ages = [
            age
            for age in (_age_days(row[2], now) for row in rows)
            if age is not None
        ]
        servers = sorted({row[0] for row in rows if row[0] is not None})
        oldest = [
            _as_utc(row[2])
            for row in rows
            if _as_utc(row[2]) is not None
        ]
        submitters.append(
            {
                "submitted_by": submitted_by,
                "open_count": len(rows),
                "total_count": total_by_submitter[submitted_by],
                "servers": servers,
                "oldest_open_at": min(oldest) if oldest else None,
                "median_open_age_days": _median(ages),
            }
        )

    open_count = len(open_rows)
    comparable_rows = [
        row
        for row in open_rows
        if row[1] is not None and row[2] is not None and row[3] is not None
    ]
    tier_change_count = sum(
        1 for row in comparable_rows if row[2] != row[3]
    )
    coverage_count = len(comparable_rows)
    coverage_ratio = (
        round(coverage_count / open_count, 6) if open_count else 0.0
    )

    return {
        "submitters": submitters,
        "by_proposed_tier": by_proposed_tier,
        "status_counts": status_counts,
        "open_tier_change_count": tier_change_count,
        "proposed_tier_change_count": tier_change_count,
        "tier_change_count": tier_change_count,
        "proposed_tier_coverage": coverage_count,
        "proposed_tier_coverage_ratio": coverage_ratio,
    }


# A descriptive alias keeps the data layer convenient for callers that use a
# build-style name.
build_submitter_backlog = get_submitter_backlog


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.metadata.create_all(engine)
    McpServerRegistry.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSession()
    try:
        db.add_all(
            [
                McpServerRegistry(server_id="server-a", risk_tier="high"),
                McpServerRegistry(server_id="server-b", risk_tier="low"),
                McpScoreDispute(
                    id=1,
                    server_id="server-a",
                    submitted_by="alice@example.com",
                    proposed_overall_risk="medium",
                    reason_category="test",
                    explanation="first open dispute",
                    status="open",
                    created_at=datetime.now(timezone.utc) - timedelta(days=4),
                ),
                McpScoreDispute(
                    id=2,
                    server_id="server-b",
                    submitted_by="alice@example.com",
                    proposed_overall_risk="medium",
                    reason_category="test",
                    explanation="second open dispute",
                    status="open",
                    created_at=datetime.now(timezone.utc) - timedelta(days=2),
                ),
                McpScoreDispute(
                    id=3,
                    server_id="server-a",
                    submitted_by="bob@example.com",
                    proposed_overall_risk="high",
                    reason_category="test",
                    explanation="resolved dispute",
                    status="resolved",
                    created_at=datetime.now(timezone.utc) - timedelta(days=8),
                ),
                McpScoreDispute(
                    id=4,
                    server_id="server-b",
                    submitted_by="carol@example.com",
                    proposed_overall_risk="medium",
                    reason_category="test",
                    explanation="tier-change dispute",
                    status="open",
                    created_at=datetime.now(timezone.utc) - timedelta(days=1),
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    local_app = FastAPI()

    @local_app.get("/api/disputes/submitter-backlog")
    def submitter_backlog(db: Session = Depends(get_session)):
        return get_submitter_backlog(db)

    def override_get_session():
        test_db = TestingSession()
        try:
            yield test_db
        finally:
            test_db.close()

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/disputes/submitter-backlog")
        assert response.status_code == 200
        payload = response.json()
        assert sum(payload["status_counts"].values()) == 4
        assert sum(payload["by_proposed_tier"].values()) == 4
        alice = next(
            item
            for item in payload["submitters"]
            if item["submitted_by"] == "alice@example.com"
        )
        assert alice["open_count"] == 2

    print("PASS")
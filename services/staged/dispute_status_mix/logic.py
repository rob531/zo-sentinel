"""logic.py -- the service's data/computation layer for dispute status triage."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


def _as_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _age_hours(created_at: Any, ended_at: Any = None) -> Optional[float]:
    created = _as_utc(created_at)
    if created is None:
        return None
    ended = _as_utc(ended_at) if ended_at is not None else datetime.now(timezone.utc)
    if ended is None:
        ended = datetime.now(timezone.utc)
    return max(0.0, (ended - created).total_seconds() / 3600.0)


def _status_label(value: Any) -> str:
    return value if isinstance(value, str) else "unknown"


def get_dispute_status_mix(
    db: Session,
    status: Optional[str] = None,
    days: Optional[int] = None,
) -> Dict[str, Any]:
    """Return the status mix and age buckets for analyst score disputes.

    ``status`` filters on the exact stored status. ``days`` is a minimum
    waiting-age filter, measured in days from creation. The current registry
    tier is joined for the registry context used by adjudication triage.
    """
    statement = (
        select(McpScoreDispute, McpServerRegistry.risk_tier)
        .select_from(McpScoreDispute)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
    )
    if status is not None:
        statement = statement.where(McpScoreDispute.status == status)

    rows = db.execute(statement).all()

    records: List[Dict[str, Any]] = []
    for dispute, _current_tier in rows:
        age = _age_hours(dispute.created_at)
        if days is not None and age is not None and age < days * 24:
            continue
        if days is not None and age is None:
            continue
        records.append(
            {
                "status": _status_label(dispute.status),
                "reason_category": dispute.reason_category,
                "age_hours": age,
            }
        )

    total = len(records)
    status_ages: Dict[str, List[float]] = {}
    status_counts: Dict[str, int] = {}
    reason_counts: Dict[str, int] = {}

    for record in records:
        status_name = record["status"]
        status_counts[status_name] = status_counts.get(status_name, 0) + 1
        age = record["age_hours"]
        if age is not None:
            status_ages.setdefault(status_name, []).append(float(age))
        category = record["reason_category"]
        if category is not None:
            reason_counts[category] = reason_counts.get(category, 0) + 1

    by_status = []
    for status_name in sorted(status_counts):
        ages = status_ages.get(status_name, [])
        by_status.append(
            {
                "status": status_name,
                "count": status_counts[status_name],
                "share": float(status_counts[status_name]) / total if total else 0.0,
                "median_age_hours": float(median(ages)) if ages else None,
            }
        )

    by_reason_category = [
        {"reason_category": category, "count": reason_counts[category]}
        for category in sorted(reason_counts)
    ]

    open_awaiting = {"lt_1": 0, "d1_7": 0, "gt_7": 0}
    for dispute, _current_tier in rows:
        if _status_label(dispute.status).lower() != "open":
            continue
        age = _age_hours(dispute.created_at)
        if age is None:
            continue
        age_days = age / 24.0
        if age_days < 1:
            open_awaiting["lt_1"] += 1
        elif age_days <= 7:
            open_awaiting["d1_7"] += 1
        else:
            open_awaiting["gt_7"] += 1

    return {
        "total": int(total),
        "by_status": by_status,
        "by_reason_category": by_reason_category,
        "open_awaiting_days": open_awaiting,
    }


# Kept as a descriptive alias for callers that use the service name directly.
compute_status_mix = get_dispute_status_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    McpScoreDispute.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestingSession() as test_db:
        test_db.add_all(
            [
                McpServerRegistry(server_id="server-1", risk_tier="low", verdict="approved"),
                McpServerRegistry(server_id="server-2", risk_tier="high", verdict="blocked"),
            ]
        )
        test_db.flush()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        test_db.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id="server-1",
                    submitted_by="analyst-1",
                    proposed_overall_risk="high",
                    proposed_axes=None,
                    reason_category="model_behavior",
                    explanation="The analyst requested a score review.",
                    status="open",
                    created_at=now,
                ),
                McpScoreDispute(
                    id=2,
                    server_id="server-2",
                    submitted_by="analyst-2",
                    proposed_overall_risk="low",
                    proposed_axes=None,
                    reason_category="false_positive",
                    explanation="The analyst disputed the generated score.",
                    status="open",
                    created_at=now,
                ),
                McpScoreDispute(
                    id=3,
                    server_id="server-1",
                    submitted_by="analyst-1",
                    proposed_overall_risk="medium",
                    proposed_axes=None,
                    reason_category="model_behavior",
                    explanation="The score dispute was reviewed.",
                    status="resolved",
                    admin_note="Adjusted after review.",
                    created_at=now,
                    resolved_at=now,
                ),
                McpScoreDispute(
                    id=4,
                    server_id="server-2",
                    submitted_by="analyst-2",
                    proposed_overall_risk="critical",
                    proposed_axes=None,
                    reason_category="policy_mismatch",
                    explanation="The score dispute was rejected.",
                    status="rejected",
                    admin_note="The original score was retained.",
                    created_at=now,
                    resolved_at=now,
                ),
            ]
        )
        test_db.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/disputes/status-mix")
    def dispute_status_mix(
        session: Session = Depends(get_session),
        status: Optional[str] = None,
        days: Optional[int] = None,
    ):
        return get_dispute_status_mix(session, status=status, days=days)

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/status-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["open_awaiting_days"]["lt_1"] == 2
        assert payload["open_awaiting_days"]["d1_7"] == 0
        assert payload["open_awaiting_days"]["gt_7"] == 0
        assert len(payload["by_reason_category"]) >= 1
        assert sum(item["count"] for item in payload["by_reason_category"]) == 4

    print("PASS")
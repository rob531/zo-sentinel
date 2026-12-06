from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


def _as_iso8601(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _age_days(created_at: datetime, now: datetime) -> int:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return max(0, (now - created_at).days)


def get_dispute_queue(
    db: Session,
    status: str | None = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return a filtered summary and ordered items for the dispute queue."""
    try:
        effective_limit = int(limit)
    except (TypeError, ValueError):
        effective_limit = 50
    effective_limit = max(1, min(200, effective_limit))

    filters = []
    if status is not None:
        filters.append(McpScoreDispute.status == status)

    status_rows = db.execute(
        select(McpScoreDispute.status, func.count(McpScoreDispute.id))
        .where(*filters)
        .group_by(McpScoreDispute.status)
        .order_by(McpScoreDispute.status)
    ).all()
    by_status = {
        row_status: int(count)
        for row_status, count in status_rows
        if row_status is not None
    }

    rows = db.execute(
        select(McpScoreDispute, McpServerRegistry)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
        .where(*filters)
        .order_by(
            McpScoreDispute.created_at.desc(),
            McpScoreDispute.id.desc(),
        )
        .limit(effective_limit)
    ).all()

    now = datetime.now(timezone.utc)
    items: list[Dict[str, Any]] = []
    for dispute, server in rows:
        items.append(
            {
                "id": int(dispute.id),
                "server_id": str(dispute.server_id),
                "server_name": server.name if server is not None else None,
                "current_risk_tier": (
                    server.risk_tier if server is not None else None
                ),
                "submitted_by": str(dispute.submitted_by),
                "proposed_overall_risk": dispute.proposed_overall_risk,
                "reason_category": dispute.reason_category,
                "status": dispute.status,
                "created_at": _as_iso8601(dispute.created_at),
                "resolved_at": _as_iso8601(dispute.resolved_at),
                "age_days": _age_days(dispute.created_at, now),
            }
        )

    oldest_open_age_days = 0
    if status is None or status == "OPEN":
        oldest_open = db.execute(
            select(McpScoreDispute.created_at)
            .where(McpScoreDispute.status == "OPEN")
            .order_by(McpScoreDispute.created_at.asc())
            .limit(1)
        ).scalar_one_or_none()
        if oldest_open is not None:
            oldest_open_age_days = _age_days(oldest_open, now)

    return {
        "total": sum(by_status.values()),
        "by_status": by_status,
        "oldest_open_age_days": oldest_open_age_days,
        "items": items,
    }


get_dispute_workflow_queue = get_dispute_queue


if __name__ == "__main__":
    from datetime import timedelta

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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-alpha",
                    name="Alpha Server",
                    risk_tier="HIGH",
                    verdict="REVIEW",
                ),
                McpServerRegistry(
                    server_id="server-beta",
                    name="Beta Server",
                    risk_tier="LOW",
                    verdict="APPROVED",
                ),
            ]
        )
        session.flush()

        base_time = datetime.now(timezone.utc) - timedelta(days=10)
        session.add_all(
            [
                McpScoreDispute(
                    server_id="server-alpha",
                    submitted_by="reviewer-a",
                    proposed_overall_risk="HIGH",
                    reason_category="SCORE_MISMATCH",
                    explanation="Alpha review",
                    status="OPEN",
                    created_at=base_time,
                ),
                McpScoreDispute(
                    server_id="server-beta",
                    submitted_by="reviewer-b",
                    proposed_overall_risk="LOW",
                    reason_category="CONTEXT_MISSING",
                    explanation="Beta review",
                    status="OPEN",
                    created_at=base_time + timedelta(days=1),
                ),
                McpScoreDispute(
                    server_id="server-alpha",
                    submitted_by="reviewer-a",
                    proposed_overall_risk="MEDIUM",
                    reason_category="TIER_CHANGE",
                    explanation="Resolved review",
                    status="RESOLVED",
                    created_at=base_time + timedelta(days=2),
                    resolved_at=base_time + timedelta(days=3),
                ),
                McpScoreDispute(
                    server_id="server-beta",
                    submitted_by="reviewer-b",
                    proposed_overall_risk="LOW",
                    reason_category="DUPLICATE",
                    explanation="Rejected review",
                    status="REJECTED",
                    created_at=base_time + timedelta(days=4),
                    resolved_at=base_time + timedelta(days=5),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/disputes/queue")
    def dispute_queue_endpoint(
        status: str | None = None,
        limit: int = 50,
        db: Session = Depends(get_session),
    ):
        return get_dispute_queue(db, status=status, limit=limit)

    with TestClient(that_app) as client:
        response = client.get("/api/disputes/queue")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert sum(payload["by_status"].values()) == 4

        open_response = client.get(
            "/api/disputes/queue",
            params={"status": "OPEN"},
        )
        assert open_response.status_code == 200
        open_payload = open_response.json()
        assert open_payload["items"]
        assert all(item["status"] == "OPEN" for item in open_payload["items"])

        limited_response = client.get(
            "/api/disputes/queue",
            params={"limit": 1},
        )
        assert limited_response.status_code == 200
        limited_payload = limited_response.json()
        assert len(limited_payload["items"]) == 1

        assert all(
            {"id", "server_id", "created_at"}.issubset(item)
            for item in payload["items"]
        )

    print("PASS")
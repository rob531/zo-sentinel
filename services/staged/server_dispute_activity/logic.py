from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpScoreDispute


def _utc_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_server_dispute_activity(
    db: Session, days: int = 30, limit: int = 20
) -> Dict[str, Any]:
    """Compute server dispute activity for the requested time window."""
    now = datetime.now(timezone.utc)
    window_days = max(0, int(days))
    row_limit = max(0, int(limit))
    cutoff = now - timedelta(days=window_days)

    rows = db.execute(
        select(
            McpScoreDispute.server_id,
            McpScoreDispute.status,
            McpScoreDispute.reason_category,
            McpScoreDispute.admin_note,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()

    status_mix: Dict[str, int] = {}
    reason_category_mix: Dict[str, int] = {}
    resolution_latencies: List[float] = []
    servers: Dict[str, Dict[str, Any]] = {}

    for server_id, status, reason_category, admin_note, created_at, resolved_at in rows:
        created = _utc_datetime(created_at)
        if created is None or created < cutoff:
            continue

        status_value = status or "UNKNOWN"
        category_value = reason_category or "unknown"
        status_mix[status_value] = status_mix.get(status_value, 0) + 1
        reason_category_mix[category_value] = reason_category_mix.get(category_value, 0) + 1

        server_key = str(server_id)
        server = servers.setdefault(
            server_key,
            {
                "server_id": server_key,
                "open_disputes": 0,
                "oldest_open_days": 0,
                "total_disputes": 0,
                "has_admin_note": False,
            },
        )
        server["total_disputes"] += 1
        if admin_note is not None:
            server["has_admin_note"] = True

        if status_value != "RESOLVED":
            server["open_disputes"] += 1
            age_days = max(0, (now.date() - created.date()).days)
            server["oldest_open_days"] = max(server["oldest_open_days"], age_days)
            continue

        resolved = _utc_datetime(resolved_at)
        if resolved is not None:
            resolution_latencies.append(
                max(0.0, (resolved - created).total_seconds() / 86400.0)
            )

    ordered_servers = sorted(
        servers.values(),
        key=lambda item: (-item["open_disputes"], item["server_id"]),
    )[:row_limit]

    mean_resolution_days = (
        sum(resolution_latencies) / len(resolution_latencies)
        if resolution_latencies
        else None
    )

    return {
        "generated_at": now.isoformat(),
        "window_days": window_days,
        "status_mix": status_mix,
        "reason_category_mix": reason_category_mix,
        "mean_resolution_days": mean_resolution_days,
        "servers": ordered_servers,
        "total_open": sum(item["open_disputes"] for item in servers.values()),
    }


def server_dispute_activity(
    db: Session, days: int = 30, limit: int = 20
) -> Dict[str, Any]:
    """Compatibility alias for the service's activity computation."""
    return get_server_dispute_activity(db, days=days, limit=limit)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id="S1",
                    submitted_by="user-1",
                    proposed_overall_risk=0.8,
                    proposed_axes={"a": 1},
                    reason_category="RISK",
                    explanation="test",
                    status="OPEN",
                    admin_note=None,
                    created_at=now - timedelta(days=1),
                    resolved_at=None,
                ),
                McpScoreDispute(
                    id=2,
                    server_id="S1",
                    submitted_by="user-1",
                    proposed_overall_risk=0.7,
                    proposed_axes={"a": 1},
                    reason_category="RISK",
                    explanation="test",
                    status="OPEN",
                    admin_note=None,
                    created_at=now - timedelta(days=2),
                    resolved_at=None,
                ),
                McpScoreDispute(
                    id=3,
                    server_id="S1",
                    submitted_by="user-1",
                    proposed_overall_risk=0.6,
                    proposed_axes={"a": 1},
                    reason_category="OTHER",
                    explanation="test",
                    status="OPEN",
                    admin_note="reviewed",
                    created_at=now - timedelta(days=3),
                    resolved_at=None,
                ),
                McpScoreDispute(
                    id=4,
                    server_id="S2",
                    submitted_by="user-1",
                    proposed_overall_risk=0.5,
                    proposed_axes={"a": 1},
                    reason_category="OTHER",
                    explanation="test",
                    status="OPEN",
                    admin_note=None,
                    created_at=now - timedelta(days=1),
                    resolved_at=None,
                ),
                McpScoreDispute(
                    id=5,
                    server_id="S2",
                    submitted_by="user-1",
                    proposed_overall_risk=0.4,
                    proposed_axes={"a": 1},
                    reason_category="OTHER",
                    explanation="test",
                    status="RESOLVED",
                    admin_note="resolved",
                    created_at=now - timedelta(days=5),
                    resolved_at=now - timedelta(days=1),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/disputes/server-activity")
    def server_activity(
        days: int = 30,
        limit: int = 20,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_server_dispute_activity(db, days=days, limit=limit)

    def override_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/server-activity")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_open"] == 4
        assert payload["servers"][0]["server_id"] == "S1"
        assert payload["servers"][0]["open_disputes"] == 3
        assert abs(payload["mean_resolution_days"] - 4.0) < 0.01
        assert "RESOLVED" in payload["status_mix"]

    print("PASS")
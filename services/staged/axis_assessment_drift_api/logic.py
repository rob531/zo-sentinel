"""Logic for the axis assessment drift API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


_DRIFT_BUCKETS = (
    ("0-7", 0, 7),
    ("8-30", 8, 30),
    ("31-90", 31, 90),
    ("91+", 91, None),
)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _drift_days(last_assessed: datetime | None, latest_scored_at: datetime | None) -> int | None:
    if last_assessed is None or latest_scored_at is None:
        return None
    delta = _utc(latest_scored_at) - _utc(last_assessed)
    return max(0, int(delta.total_seconds() // 86400))


def _bucket_for(drift_days: int | None) -> str:
    if drift_days is None:
        return "unknown"
    for bucket, lower, upper in _DRIFT_BUCKETS:
        if drift_days >= lower and (upper is None or drift_days <= upper):
            return bucket
    return "91+"


def get_axis_assessment_drift(db: Session, days: int) -> Dict[str, Any]:
    """Return registry assessment drift and the servers with the largest drift."""
    latest_scores = (
        select(
            McpLlmAxisScore.server_id.label("server_id"),
            func.max(McpLlmAxisScore.scored_at).label("latest_scored_at"),
        )
        .group_by(McpLlmAxisScore.server_id)
        .subquery()
    )

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpServerRegistry.last_assessed,
            latest_scores.c.latest_scored_at,
        )
        .select_from(McpServerRegistry)
        .join(latest_scores, McpServerRegistry.server_id == latest_scores.c.server_id)
    ).all()

    records: List[Dict[str, Any]] = []
    for server_id, name, risk_tier, last_assessed, latest_scored_at in rows:
        drift = _drift_days(last_assessed, latest_scored_at)
        records.append(
            {
                "server_id": server_id,
                "name": name,
                "risk_tier": risk_tier,
                "last_assessed": last_assessed,
                "latest_scored_at": latest_scored_at,
                "drift_days": drift,
            }
        )

    bucket_counts: Dict[str, int] = {bucket: 0 for bucket, _, _ in _DRIFT_BUCKETS}
    bucket_counts["unknown"] = 0
    for record in records:
        bucket_counts[_bucket_for(record["drift_days"])] += 1

    stale_records = [
        record
        for record in records
        if record["drift_days"] is not None and record["drift_days"] > days
    ]
    worst = sorted(
        records,
        key=lambda record: (
            record["drift_days"] is not None,
            record["drift_days"] if record["drift_days"] is not None else -1,
        ),
        reverse=True,
    )[:10]

    servers_scored = len(records)
    stale_servers = len(stale_records)

    return {
        "days": days,
        "servers_scored": servers_scored,
        "stale_servers": stale_servers,
        "stale_ratio": stale_servers / servers_scored if servers_scored else 0.0,
        "drift_buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket, _, _ in _DRIFT_BUCKETS
        ]
        + ([{"bucket": "unknown", "count": bucket_counts["unknown"]}] if bucket_counts["unknown"] else []),
        "worst": worst,
    }


def assessment_drift(db: Session, days: int) -> Dict[str, Any]:
    """Compatibility alias for callers using the service's short name."""
    return get_axis_assessment_drift(db, days)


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
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    db = TestingSession()
    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    registry_rows = (
        McpServerRegistry(
            server_id="server-a",
            name="Server A",
            last_assessed=base,
            risk_tier="medium",
        ),
        McpServerRegistry(
            server_id="server-b",
            name="Server B",
            last_assessed=base,
            risk_tier="high",
        ),
        McpServerRegistry(
            server_id="server-c",
            name="Server C",
            last_assessed=base,
            risk_tier="low",
        ),
    )
    score_rows = (
        McpLlmAxisScore(
            id=1,
            server_id="server-a",
            axis_name="safety",
            model_version="test-1",
            scored_at=base + timedelta(days=10),
        ),
        McpLlmAxisScore(
            id=2,
            server_id="server-b",
            axis_name="safety",
            model_version="test-1",
            scored_at=base + timedelta(days=20),
        ),
        McpLlmAxisScore(
            id=3,
            server_id="server-c",
            axis_name="safety",
            model_version="test-1",
            scored_at=base + timedelta(days=40),
        ),
    )
    db.add_all(registry_rows)
    db.add_all(score_rows)
    db.commit()

    local_app = FastAPI()

    @local_app.get("/api/axis/assessment-drift")
    def axis_assessment_drift_endpoint(
        days: int = 30,
        session: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_axis_assessment_drift(session, days)

    local_app.dependency_overrides[get_session] = lambda: db
    response = TestClient(local_app).get(
        "/api/axis/assessment-drift", params={"days": 30}
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["servers_scored"] == 3
    assert sum(bucket["count"] for bucket in payload["drift_buckets"]) == 3
    print("PASS")
"""logic.py -- assessment-gap computation for the registry freshness report."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


_BUCKETS = (
    "never_assessed",
    "0-7d",
    "8-30d",
    "31-90d",
    "91-180d",
    "180d+",
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    return None


def _bucket_for_days(days: int) -> str:
    if days <= 7:
        return "0-7d"
    if days <= 30:
        return "8-30d"
    if days <= 90:
        return "31-90d"
    if days <= 180:
        return "91-180d"
    return "180d+"


def assessment_gap_report(
    db: Session,
    limit: int = 50,
    max_age_days: int = 180,
) -> Dict[str, Any]:
    """Build the assessment-gap report from the real server registry."""
    limit = max(1, min(int(limit), 200))
    max_age_days = max(1, min(int(max_age_days), 3650))
    computed_at = _utc_now()

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpServerRegistry.last_assessed,
        )
    ).all()

    grouped: Dict[str, List[Dict[str, Any]]] = {bucket: [] for bucket in _BUCKETS}

    for server_id, name, risk_tier, last_assessed in rows:
        assessed_at = _as_utc(last_assessed)
        if assessed_at is None:
            bucket = "never_assessed"
            days_since = None
        else:
            days_since = max(0, (computed_at - assessed_at).days)
            bucket = _bucket_for_days(days_since)

        grouped[bucket].append(
            {
                "server_id": server_id,
                "name": name,
                "risk_tier": risk_tier,
                "last_assessed": (
                    assessed_at.isoformat() if assessed_at is not None else None
                ),
                "days_since_assessed": days_since,
            }
        )

    buckets: List[Dict[str, Any]] = []
    for bucket in _BUCKETS:
        servers = grouped[bucket]
        servers.sort(
            key=lambda item: (
                item["days_since_assessed"] is not None,
                item["days_since_assessed"] or 0,
                str(item["name"] or ""),
            ),
            reverse=True,
        )
        visible_servers = servers[:limit]
        ages = [
            item["days_since_assessed"]
            for item in servers
            if item["days_since_assessed"] is not None
        ]
        buckets.append(
            {
                "bucket": bucket,
                "count": len(servers),
                "oldest_days": max(ages) if ages else None,
                "newest_days": min(ages) if ages else None,
                "servers": visible_servers,
            }
        )

    return {
        "buckets": buckets,
        "total": len(rows),
        "computed_at": computed_at.isoformat(),
    }


# Keep the common computation-layer entry points available to thin routers.
build_assessment_gap_report = assessment_gap_report
compute_assessment_gap = assessment_gap_report
get_assessment_gap_report = assessment_gap_report
compute_gap_report = assessment_gap_report
build_gap_report = assessment_gap_report
calculate_assessment_gap = assessment_gap_report


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    for index, days in enumerate((1, 10, 45, 200), start=1):
        session.add(
            McpServerRegistry(
                server_id=f"server-{index}",
                name=f"Server {index}",
                risk_tier="medium",
                last_assessed=now - timedelta(days=days),
            )
        )
    session.add(
        McpServerRegistry(
            server_id="server-never",
            name="Never assessed",
            risk_tier="unknown",
            last_assessed=None,
        )
    )
    session.commit()

    def override_get_session():
        yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/assessment-gap")
    def assessment_gap_endpoint(
        limit: int = Query(default=50, ge=1, le=200),
        max_age_days: int = Query(default=180, ge=1, le=3650),
        db: Session = Depends(get_session),
    ):
        return assessment_gap_report(db, limit=limit, max_age_days=max_age_days)

    response = TestClient(that_app).get(
        "/api/registry/assessment-gap",
        params={"limit": 50, "max_age_days": 180},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 5
    counts = {bucket["bucket"]: bucket["count"] for bucket in payload["buckets"]}
    assert counts == {
        "never_assessed": 1,
        "0-7d": 1,
        "8-30d": 1,
        "31-90d": 1,
        "91-180d": 0,
        "180d+": 1,
    }
    assert counts["never_assessed"] == 1
    print("PASS")
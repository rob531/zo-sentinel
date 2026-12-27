"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative application registry through the real SQLAlchemy
session and returns grouped verdict and risk-tier cohorts.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _as_iso8601(value: Any) -> Optional[str]:
    """Return a timestamp as an ISO-8601 string when one is available."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day).isoformat()
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).isoformat()
        except ValueError:
            return value
    return str(value)


def _pct(count: int, total: int) -> float:
    """Return a cohort's percentage of the registry."""
    if not total:
        return 0.0
    return (count * 100.0) / total


def get_verdict_cohort_data(db: Session) -> Dict[str, Any]:
    """Build the registry verdict and risk-tier cohort report."""
    total_servers = int(
        db.execute(select(func.count()).select_from(McpServerRegistry)).scalar() or 0
    )

    verdict_rows = db.execute(
        select(
            McpServerRegistry.verdict,
            func.count(),
            func.min(McpServerRegistry.last_seen),
            func.max(McpServerRegistry.last_seen),
        ).group_by(McpServerRegistry.verdict)
    ).all()

    verdict_cohorts: List[Dict[str, Any]] = []
    for verdict, count, first_seen, last_seen in verdict_rows:
        verdict_cohorts.append(
            {
                "verdict": verdict if verdict is not None else "unknown",
                "count": int(count),
                "pct": _pct(int(count), total_servers),
                "first_seen": _as_iso8601(first_seen),
                "last_seen": _as_iso8601(last_seen),
            }
        )

    tier_rows = db.execute(
        select(
            McpServerRegistry.risk_tier,
            func.count(),
        ).group_by(McpServerRegistry.risk_tier)
    ).all()

    tier_cohorts: List[Dict[str, Any]] = []
    for risk_tier, count in tier_rows:
        tier_cohorts.append(
            {
                "risk_tier": risk_tier if risk_tier is not None else "unknown",
                "count": int(count),
                "pct": _pct(int(count), total_servers),
            }
        )

    return {
        "total_servers": total_servers,
        "verdict_cohorts": verdict_cohorts,
        "tier_cohorts": tier_cohorts,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_verdict_cohort(db: Session) -> Dict[str, Any]:
    """Compatibility name for the registry cohort report."""
    return get_verdict_cohort_data(db)


def verdict_cohort_breakdown(db: Session) -> Dict[str, Any]:
    """Compatibility name for the registry cohort report."""
    return get_verdict_cohort_data(db)


if __name__ == "__main__":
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
    test_session = sessionmaker(bind=engine)()

    test_session.add_all(
        [
            McpServerRegistry(
                server_id="registry-1",
                verdict="trusted",
                risk_tier="low",
                registry_source="test",
                last_seen=datetime(2024, 1, 1, 12, 0, 0),
            ),
            McpServerRegistry(
                server_id="registry-2",
                verdict="trusted",
                risk_tier="low",
                registry_source="test",
                last_seen=datetime(2024, 1, 2, 12, 0, 0),
            ),
            McpServerRegistry(
                server_id="registry-3",
                verdict="suspicious",
                risk_tier="high",
                registry_source="test",
                last_seen=datetime(2024, 1, 3, 12, 0, 0),
            ),
            McpServerRegistry(
                server_id="registry-4",
                verdict=None,
                risk_tier="high",
                registry_source="test",
                last_seen=datetime(2024, 1, 4, 12, 0, 0),
            ),
        ]
    )
    test_session.commit()

    def override_session():
        yield test_session

    test_app = FastAPI()

    @test_app.get("/api/registry/verdict-cohort")
    def verdict_cohort_endpoint(session=Depends(get_session)):
        return get_verdict_cohort_data(session)

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/api/registry/verdict-cohort")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_servers"] == 4
    assert any(
        cohort["verdict"] == "trusted" and cohort["count"] == 2
        for cohort in payload["verdict_cohorts"]
    )
    assert any(
        cohort["verdict"] == "unknown"
        for cohort in payload["verdict_cohorts"]
    )
    print("PASS")
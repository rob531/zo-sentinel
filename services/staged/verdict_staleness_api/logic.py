"""Logic for verdict staleness analytics over the real application registry."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = ("0-1d", "1-7d", "7-30d", "30-90d", ">90d", "never")


def _utc_datetime(value: datetime | date | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)


def _age_band(last_assessed: datetime | date | None, now: datetime) -> str:
    assessed = _utc_datetime(last_assessed)
    if assessed is None:
        return "never"

    age_seconds = max(0.0, (now - assessed).total_seconds())
    age_days = age_seconds / 86400.0

    if age_days <= 1:
        return "0-1d"
    if age_days <= 7:
        return "1-7d"
    if age_days <= 30:
        return "7-30d"
    if age_days <= 90:
        return "30-90d"
    return ">90d"


def compute_staleness(db: Session, days: int) -> Dict[str, Any]:
    """Return the staleness distribution for all registry servers."""
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            McpServerRegistry.last_assessed,
            McpServerRegistry.last_seen,
        )
    ).all()

    verdicts: Dict[str, Dict[str, int]] = {}
    never_assessed = 0
    total_servers = 0

    for row in rows:
        total_servers += 1
        if row.risk_tier is not None and row.last_assessed is None:
            never_assessed += 1

        if row.verdict is None:
            continue
        verdict = row.verdict if isinstance(row.verdict, str) else str(row.verdict)
        counts = verdicts.setdefault(verdict, {band: 0 for band in _BANDS})
        counts[_age_band(row.last_assessed, now)] += 1

    buckets: List[Dict[str, Any]] = []
    for verdict in sorted(verdicts):
        for band in _BANDS:
            buckets.append(
                {
                    "verdict": verdict,
                    "band": band,
                    "count": int(verdicts[verdict][band]),
                }
            )

    return {
        "days": int(days),
        "generated_at": now.isoformat(),
        "buckets": buckets,
        "never_assessed": int(never_assessed),
        "total_servers": int(total_servers),
    }


def get_staleness(db: Session, days: int) -> Dict[str, Any]:
    return compute_staleness(db, days)


def get_staleness_data(db: Session, days: int) -> Dict[str, Any]:
    return compute_staleness(db, days)


def staleness_report(db: Session, days: int) -> Dict[str, Any]:
    return compute_staleness(db, days)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)

    now = datetime.now(timezone.utc)
    with Session(test_engine) as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="staleness-safe-1",
                    verdict="safe",
                    risk_tier="low",
                    last_assessed=now - timedelta(days=2),
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="staleness-suspicious-1",
                    verdict="suspicious",
                    risk_tier="medium",
                    last_assessed=now - timedelta(days=2),
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="staleness-malicious-1",
                    verdict="malicious",
                    risk_tier="high",
                    last_assessed=now - timedelta(days=45),
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="staleness-unassessed-1",
                    verdict="safe",
                    risk_tier="high",
                    last_assessed=None,
                    last_seen=now,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with Session(test_engine) as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/verdict/staleness")
    def staleness_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return compute_staleness(db, days)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/verdict/staleness?days=30")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert payload["never_assessed"] == 1
    assert all(
        isinstance(bucket["count"], int) and bucket["count"] >= 0
        for bucket in payload["buckets"]
    )
    print("PASS")
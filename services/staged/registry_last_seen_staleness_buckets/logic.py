"""Data and computation layer for registry last-seen staleness buckets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = ("<1d", "1-7d", "7-30d", "30-90d", ">90d")
_BAND_SECONDS = {
    "<1d": 1 * 24 * 60 * 60,
    "1-7d": 7 * 24 * 60 * 60,
    "7-30d": 30 * 24 * 60 * 60,
    "30-90d": 90 * 24 * 60 * 60,
}


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _band_for_age(age_seconds: float) -> str:
    if age_seconds < _BAND_SECONDS["<1d"]:
        return "<1d"
    if age_seconds <= _BAND_SECONDS["1-7d"]:
        return "1-7d"
    if age_seconds <= _BAND_SECONDS["7-30d"]:
        return "7-30d"
    if age_seconds <= _BAND_SECONDS["30-90d"]:
        return "30-90d"
    return ">90d"


def get_staleness_buckets(db: Session, days: int = 30) -> Dict[str, object]:
    """Return registry servers bucketed by the age of their last observation."""
    if days < 0:
        raise ValueError("days must be non-negative")

    rows = db.execute(
        select(
            McpServerRegistry.last_seen,
            McpServerRegistry.risk_tier,
        )
    ).all()

    now = datetime.now(timezone.utc)
    counts = {band: 0 for band in _BANDS}
    tier_mix: Dict[str, Dict[str, int]] = {band: {} for band in _BANDS}
    never_seen_count = 0

    for last_seen, risk_tier in rows:
        if last_seen is None:
            never_seen_count += 1
            continue

        age_seconds = max(0.0, (now - _as_utc(last_seen)).total_seconds())
        band = _band_for_age(age_seconds)
        counts[band] += 1
        tier = risk_tier or "unknown"
        tier_mix[band][tier] = tier_mix[band].get(tier, 0) + 1

    total = len(rows)
    buckets = [
        {
            "band": band,
            "count": counts[band],
            "share": (counts[band] / total) if total else 0.0,
            "tier_mix": tier_mix[band],
        }
        for band in _BANDS
    ]

    return {
        "days": days,
        "buckets": buckets,
        "total": total,
        "never_seen_count": never_seen_count,
    }


def get_last_seen_staleness_buckets(
    db: Session, days: int = 30
) -> Dict[str, object]:
    """Compatibility alias for the service's public computation function."""
    return get_staleness_buckets(db, days)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)

    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    now = datetime.now(timezone.utc)

    session.add_all(
        [
            McpServerRegistry(server_id="now", last_seen=now),
            McpServerRegistry(
                server_id="three-days", last_seen=now - timedelta(days=3)
            ),
            McpServerRegistry(
                server_id="sixty-days", last_seen=now - timedelta(days=60)
            ),
            McpServerRegistry(server_id="never-seen", last_seen=None),
        ]
    )
    session.commit()

    def override_get_session():
        return session

    test_app = FastAPI()

    @test_app.get("/api/registry/last-seen-staleness")
    def last_seen_staleness(
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return get_staleness_buckets(db, days=90)

    test_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/registry/last-seen-staleness")
    assert response.status_code == 200
    payload = response.json()
    populated = [bucket for bucket in payload["buckets"] if bucket["count"] > 0]
    assert len(populated) == 3
    assert payload["never_seen_count"] == 1
    assert payload["total"] == 4
    print("PASS")


if __name__ == "__main__":
    _self_test()
"""Data/computation layer for scanned-recency bands."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BAND_NAMES = (
    "never_scanned",
    "under_24h",
    "one_to_seven_days",
    "seven_to_thirty_days",
    "over_30_days",
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _band_for_age(age: timedelta) -> str:
    if age < timedelta(days=1):
        return "under_24h"
    if age < timedelta(days=7):
        return "one_to_seven_days"
    if age <= timedelta(days=30):
        return "seven_to_thirty_days"
    return "over_30_days"


def scanned_recency_band(db: Session = Depends(get_session)) -> Dict[str, object]:
    """Return server counts and risk-tier mixes grouped by last-scanned age."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.last_scanned,
            McpServerRegistry.risk_tier,
        )
    ).all()

    counts = {name: 0 for name in BAND_NAMES}
    tiers = {name: {} for name in BAND_NAMES}
    now = _utc_now()

    for _server_id, last_scanned, risk_tier in rows:
        if last_scanned is None:
            band = "never_scanned"
        else:
            scanned_at = _as_utc(last_scanned)
            age = max(timedelta(0), now - scanned_at)
            band = _band_for_age(age)

        counts[band] += 1
        tier_name = str(risk_tier) if risk_tier is not None else "unknown"
        tiers[band][tier_name] = tiers[band].get(tier_name, 0) + 1

    bands: List[Dict[str, object]] = [
        {
            "band": band,
            "servers": counts[band],
            "tiers": dict(tiers[band]),
        }
        for band in BAND_NAMES
    ]

    return {
        "total_servers": len(rows),
        "bands": bands,
    }


def get_scanned_recency_band(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for direct use with an app.db session."""
    return scanned_recency_band(db)


if __name__ == "__main__":
    from fastapi import FastAPI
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
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    test_db.add_all(
        [
            McpServerRegistry(
                server_id="recency-null",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="recency-recent",
                last_scanned=_utc_now() - timedelta(hours=2),
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="recency-week",
                last_scanned=_utc_now() - timedelta(days=3),
                risk_tier="medium",
            ),
            McpServerRegistry(
                server_id="recency-old",
                last_scanned=_utc_now() - timedelta(days=40),
                risk_tier="critical",
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/scanned-recency-band")
    def scanned_recency_band_endpoint(db: Session = Depends(get_session)):
        return scanned_recency_band(db)

    response = TestClient(that_app).get("/api/registry/scanned-recency-band")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert any(band["band"] == "never_scanned" for band in payload["bands"])
    assert sum(band["servers"] for band in payload["bands"]) == 4

    test_db.close()
    test_engine.dispose()
    print("PASS")
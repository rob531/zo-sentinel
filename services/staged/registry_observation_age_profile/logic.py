"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = (
    "same-day",
    "1-7d",
    "8-30d",
    "31-90d",
    "91-365d",
    "365d+",
)


def _as_datetime(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    return value


def _age_days(first_seen: Any, last_seen: Any) -> int:
    first_seen = _as_datetime(first_seen)
    last_seen = _as_datetime(last_seen)
    if first_seen is None or last_seen is None:
        return 0
    try:
        delta = last_seen - first_seen
    except TypeError:
        return 0
    if isinstance(delta, timedelta):
        return max(0, delta.days)
    return max(0, int(delta))


def _band_for_age(age_days: int) -> str:
    if age_days <= 0:
        return "same-day"
    if age_days <= 7:
        return "1-7d"
    if age_days <= 30:
        return "8-30d"
    if age_days <= 90:
        return "31-90d"
    if age_days <= 365:
        return "91-365d"
    return "365d+"


def observation_age_profile(db: Session) -> Dict[str, Any]:
    """Build the registry observation-age profile from the real registry table."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.first_seen,
            McpServerRegistry.last_seen,
            McpServerRegistry.last_scanned,
            McpServerRegistry.scan_count,
            McpServerRegistry.verdict,
            McpServerRegistry.registry_source,
        )
    ).all()

    bands = {
        band: {
            "band": band,
            "servers": 0,
            "scan_count_total": 0,
            "never_scanned": 0,
            "no_verdict": 0,
        }
        for band in _BANDS
    }

    for row in rows:
        band = bands[_band_for_age(_age_days(row.first_seen, row.last_seen))]
        band["servers"] += 1
        band["scan_count_total"] += int(row.scan_count or 0)
        if row.last_scanned is None:
            band["never_scanned"] += 1
        if row.verdict is None:
            band["no_verdict"] += 1

    return {
        "total_servers": len(rows),
        "bands": [bands[band] for band in _BANDS],
    }


def get_observation_age_profile(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """FastAPI-compatible wrapper for the observation-age profile."""
    return observation_age_profile(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        base = datetime(2024, 1, 1, 12, 0, 0)
        session.add_all(
            [
                McpServerRegistry(
                    server_id="age-0-a",
                    first_seen=base,
                    last_seen=base,
                    last_scanned=base,
                    scan_count=3,
                    verdict="trusted",
                    registry_source="test",
                ),
                McpServerRegistry(
                    server_id="age-0-b",
                    first_seen=base,
                    last_seen=base + timedelta(hours=8),
                    last_scanned=None,
                    scan_count=1,
                    verdict=None,
                    registry_source="test",
                ),
                McpServerRegistry(
                    server_id="age-3",
                    first_seen=base,
                    last_seen=base + timedelta(days=3),
                    last_scanned=base,
                    scan_count=2,
                    verdict="trusted",
                    registry_source="test",
                ),
                McpServerRegistry(
                    server_id="age-10",
                    first_seen=base,
                    last_seen=base + timedelta(days=10),
                    last_scanned=base,
                    scan_count=4,
                    verdict="unknown",
                    registry_source="test",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/observation-age-profile")
    def observation_age_profile_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return observation_age_profile(db)

    response = TestClient(that_app).get("/api/registry/observation-age-profile")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_servers"] == 4
    assert payload["bands"][0]["servers"] == 2
    assert payload["bands"][0]["never_scanned"] == 1
    print("PASS")
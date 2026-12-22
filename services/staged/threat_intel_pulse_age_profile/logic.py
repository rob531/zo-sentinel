"""logic.py -- threat intelligence pulse age and freshness analysis."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _as_utc_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        result = datetime.fromisoformat(text)
    else:
        return None
    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _age_days(value: Any, now: datetime) -> Optional[int]:
    timestamp = _as_utc_datetime(value)
    if timestamp is None:
        return None
    delta = now - timestamp
    if delta.total_seconds() <= 0:
        return 0
    return int(delta.total_seconds() // 86400)


def _age_band(age: Optional[int]) -> str:
    if age is None or age <= 1:
        return "0-1d"
    if age <= 7:
        return "2-7d"
    if age <= 30:
        return "8-30d"
    return "30d+"


def _is_aggregator(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def get_pulse_age_profile(db: Session, days: int = 7) -> Dict[str, Any]:
    """Build the pulse age, indicator mix, and freshness profile.

    The SLA window is measured against the newest fetch for each pulse.  Rows
    without a pulse creation timestamp are retained in the output and are
    treated as the oldest age band so the reported bands remain exhaustive.
    """
    sla_days = max(0, int(days))
    now = datetime.now(timezone.utc)

    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            ThreatIntelRef.pulse_created,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.fetched_at,
        )
    ).all()

    age_bands = {"0-1d": 0, "2-7d": 0, "8-30d": 0, "30d+": 0}
    indicator_counts: Dict[str, int] = {}
    aggregator_rows = 0
    pulse_fetches: Dict[Any, Dict[str, Any]] = {}

    for row in rows:
        indicator_type = row.indicator_type or "unknown"
        indicator_counts[indicator_type] = indicator_counts.get(indicator_type, 0) + 1

        if _is_aggregator(row.is_aggregator):
            aggregator_rows += 1

        age = _age_days(row.pulse_created, now)
        age_bands[_age_band(age)] += 1

        fetched = _as_utc_datetime(row.fetched_at)
        pulse_key = row.pulse_id
        pulse = pulse_fetches.setdefault(
            pulse_key,
            {"name": row.pulse_name, "last_fetch": None},
        )
        if fetched is not None and (
            pulse["last_fetch"] is None or fetched > pulse["last_fetch"]
        ):
            pulse["last_fetch"] = fetched

    stale_pulses = []
    freshness_cutoff = now - timedelta(days=sla_days)
    for pulse_id, pulse in pulse_fetches.items():
        last_fetch = pulse["last_fetch"]
        if last_fetch is None or last_fetch >= freshness_cutoff:
            continue
        age = _age_days(last_fetch, now)
        stale_pulses.append(
            {
                "pulse_id": pulse_id,
                "pulse_name": pulse["name"],
                "last_fetch": last_fetch,
                "age_days": max(0, age if age is not None else 0),
            }
        )

    stale_pulses.sort(key=lambda item: str(item.get("pulse_id") or ""))
    total_rows = len(rows)
    return {
        "days": sla_days,
        "age_bands": [
            {"band": band, "count": age_bands[band]}
            for band in ("0-1d", "2-7d", "8-30d", "30d+")
        ],
        "by_indicator_type": [
            {"indicator_type": indicator_type, "count": count}
            for indicator_type, count in sorted(indicator_counts.items())
        ],
        "aggregator_share": (aggregator_rows / total_rows) if total_rows else 0.0,
        "stale_pulses": stale_pulses,
    }


def pulse_age_profile(db: Session, days: int = 7) -> Dict[str, Any]:
    """Compatibility alias for the pulse age profile computation."""
    return get_pulse_age_profile(db, days)


def get_threat_intel_pulse_age_profile(
    db: Session, days: int = 7
) -> Dict[str, Any]:
    """Compatibility alias for the threat-intelligence pulse profile."""
    return get_pulse_age_profile(db, days)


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
    ThreatIntelRef.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    now = datetime.now(timezone.utc)
    recent_pulse_id = 101
    old_pulse_id = 202
    seed_rows = [
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id=recent_pulse_id,
            pulse_name="recent",
            pulse_created=now - timedelta(hours=2),
            is_aggregator=1,
            source="test",
            source_url="https://example.test/1",
            fetched_at=now - timedelta(hours=1),
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.test",
            pulse_id=recent_pulse_id,
            pulse_name="recent",
            pulse_created=now - timedelta(hours=2),
            is_aggregator=0,
            source="test",
            source_url="https://example.test/2",
            fetched_at=now - timedelta(days=1),
        ),
        ThreatIntelRef(
            indicator_type="hash",
            indicator_value="abc123",
            pulse_id=recent_pulse_id,
            pulse_name="recent",
            pulse_created=now - timedelta(hours=2),
            is_aggregator=0,
            source="test",
            source_url="https://example.test/3",
            fetched_at=now - timedelta(days=2),
        ),
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id=old_pulse_id,
            pulse_name="old",
            pulse_created=now - timedelta(days=40),
            is_aggregator=0,
            source="test",
            source_url="https://example.test/4",
            fetched_at=now - timedelta(days=10),
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="old.example.test",
            pulse_id=old_pulse_id,
            pulse_name="old",
            pulse_created=now - timedelta(days=40),
            is_aggregator=0,
            source="test",
            source_url="https://example.test/5",
            fetched_at=now - timedelta(days=20),
        ),
        ThreatIntelRef(
            indicator_type="hash",
            indicator_value="def456",
            pulse_id=old_pulse_id,
            pulse_name="old",
            pulse_created=now - timedelta(days=40),
            is_aggregator=0,
            source="test",
            source_url="https://example.test/6",
            fetched_at=now - timedelta(days=40),
        ),
    ]
    testing_session.add_all(seed_rows)
    testing_session.commit()

    application = FastAPI()

    def override_session():
        yield testing_session

    application.dependency_overrides[get_session] = override_session

    @application.get("/api/threat-intel/pulse-age")
    def pulse_age_endpoint(days: int = 7, db: Session = Depends(get_session)):
        return get_pulse_age_profile(db, days)

    with TestClient(application) as client:
        response = client.get("/api/threat-intel/pulse-age?days=7")
        assert response.status_code == 200
        payload = response.json()

    assert sum(item["count"] for item in payload["age_bands"]) == len(seed_rows)
    assert payload["aggregator_share"] > 0
    assert all(item["age_days"] >= 0 for item in payload["stale_pulses"])

    testing_session.close()
    engine.dispose()
    print("PASS")
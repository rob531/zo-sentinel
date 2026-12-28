"""logic.py -- threat-intel aggregator profile data and computation layer."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


GroupKey = Tuple[bool, str]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_seconds(value: datetime, now: datetime) -> float:
    return (now - _as_utc(value)).total_seconds()


def fetch_age_stats(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Optional[float]]:
    """Return the maximum and median age of fetched indicators in seconds."""
    current = now or datetime.now(timezone.utc)
    fetched = db.execute(
        select(ThreatIntelRef.fetched_at)
        .where(ThreatIntelRef.fetched_at.is_not(None))
    ).scalars().all()

    ages = sorted(_age_seconds(value, current) for value in fetched)
    if not ages:
        return {"max_age_seconds": None, "median_age_seconds": None}

    midpoint = len(ages) // 2
    if len(ages) % 2:
        median = ages[midpoint]
    else:
        median = (ages[midpoint - 1] + ages[midpoint]) / 2

    return {
        "max_age_seconds": ages[-1],
        "median_age_seconds": median,
    }


def build_aggregator_profile(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Build a read-only profile of aggregator and single-source indicators."""
    current = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.fetched_at,
        )
    ).all()

    grouped: Dict[GroupKey, Dict[str, Any]] = {}
    for indicator_type, is_aggregator, pulse_id, fetched_at in rows:
        key = (bool(is_aggregator), indicator_type)
        group = grouped.setdefault(
            key,
            {
                "rows": 0,
                "pulse_ids": set(),
                "fetched_at": [],
            },
        )
        group["rows"] += 1
        if pulse_id is not None:
            group["pulse_ids"].add(pulse_id)
        if fetched_at is not None:
            group["fetched_at"].append(fetched_at)

    by_type: Dict[str, Dict[str, Any]] = {}
    for (is_aggregator, indicator_type), group in grouped.items():
        entry = by_type.setdefault(
            indicator_type,
            {
                "indicator_type": indicator_type,
                "rows": 0,
                "aggregator_rows": 0,
                "pulse_ids": set(),
                "fetched_at": [],
            },
        )
        entry["rows"] += group["rows"]
        if is_aggregator:
            entry["aggregator_rows"] += group["rows"]
        entry["pulse_ids"].update(group["pulse_ids"])
        entry["fetched_at"].extend(group["fetched_at"])

    all_fetched = [value for value in by_type.values() for value in value["fetched_at"]]
    newest = max(all_fetched) if all_fetched else None
    oldest = min(all_fetched) if all_fetched else None

    aggregator_pulse_ids = {
        pulse_id
        for (is_aggregator, _), group in grouped.items()
        if is_aggregator
        for pulse_id in group["pulse_ids"]
    }

    result_by_type: List[Dict[str, Any]] = []
    for indicator_type in sorted(by_type):
        entry = by_type[indicator_type]
        result_by_type.append(
            {
                "indicator_type": indicator_type,
                "rows": int(entry["rows"]),
                "aggregator_rows": int(entry["aggregator_rows"]),
                "distinct_pulses": len(entry["pulse_ids"]),
                "newest_fetched_at": max(entry["fetched_at"])
                if entry["fetched_at"]
                else None,
                "oldest_fetched_at": min(entry["fetched_at"])
                if entry["fetched_at"]
                else None,
            }
        )

    # Keep age computation on the same real data path even though the route
    # contract currently exposes only the indicator counts and timestamps.
    fetch_age_stats(db, current)

    return {
        "total_indicators": sum(int(group["rows"]) for group in grouped.values()),
        "aggregator_row_count": sum(
            int(group["rows"])
            for (is_aggregator, _), group in grouped.items()
            if is_aggregator
        ),
        "aggregator_pulse_count": len(aggregator_pulse_ids),
        "by_indicator_type": result_by_type,
    }


def get_aggregator_profile(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    return build_aggregator_profile(db, now)


def build_profile(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    return build_aggregator_profile(db, now)


def aggregate_profile(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    return build_aggregator_profile(db, now)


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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()

    base_time = datetime.now(timezone.utc).replace(tzinfo=None)
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Aggregator pulse",
                pulse_created=base_time,
                is_aggregator=True,
                source="feed-a",
                source_url="https://feed-a.example/ip",
                fetched_at=base_time,
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-2",
                pulse_name="Aggregator pulse",
                pulse_created=base_time,
                is_aggregator=True,
                source="feed-b",
                source_url="https://feed-b.example/domain",
                fetched_at=base_time,
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-3",
                pulse_name="Single source",
                pulse_created=base_time,
                is_aggregator=False,
                source="feed-c",
                source_url="https://feed-c.example/ip",
                fetched_at=base_time,
            ),
            ThreatIntelRef(
                indicator_type="hash",
                indicator_value="a" * 64,
                pulse_id="pulse-4",
                pulse_name="Single source",
                pulse_created=base_time,
                is_aggregator=False,
                source="feed-d",
                source_url="https://feed-d.example/hash",
                fetched_at=base_time,
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/aggregator-profile")
    def aggregator_profile_route(db: Session = Depends(get_session)):
        return build_aggregator_profile(db)

    test_app.dependency_overrides[get_session] = lambda: session

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/aggregator-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_indicators"] == 4
        assert payload["aggregator_row_count"] == 2
        assert len(payload["by_indicator_type"]) == 3

    session.close()
    engine.dispose()
    print("PASS")
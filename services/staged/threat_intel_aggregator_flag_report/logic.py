"""logic.py -- threat intelligence aggregator flag aggregation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


AGE_BUCKETS = ("0-1d", "1-7d", "7-30d", "30d+")


def _normalise_datetime(value: datetime, now: datetime) -> tuple[datetime, datetime]:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)

    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    return value, now


def _age_bucket(fetched_at: datetime, now: datetime) -> str:
    fetched_at, now = _normalise_datetime(fetched_at, now)
    age_seconds = max(0.0, (now - fetched_at).total_seconds())
    age_days = age_seconds / 86400.0

    if age_days < 1:
        return "0-1d"
    if age_days < 7:
        return "1-7d"
    if age_days < 30:
        return "7-30d"
    return "30d+"


def build_aggregator_flag_report(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Build the aggregator-flag report from threat_intel_refs."""
    generated_at = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(
            ThreatIntelRef.source,
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.fetched_at,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    total_refs = 0
    total_aggregator_true = 0

    for source, indicator_type, is_aggregator, fetched_at in rows:
        source_name = source or "unknown"
        if source_name not in grouped:
            grouped[source_name] = {
                "source": source_name,
                "total": 0,
                "aggregator_true": 0,
                "aggregator_false": 0,
                "indicator_types": set(),
                "age_buckets": {bucket: 0 for bucket in AGE_BUCKETS},
            }

        entry = grouped[source_name]
        entry["total"] += 1
        if bool(is_aggregator):
            entry["aggregator_true"] += 1
            total_aggregator_true += 1
        else:
            entry["aggregator_false"] += 1

        if indicator_type is not None:
            entry["indicator_types"].add(indicator_type)
        if fetched_at is not None:
            entry["age_buckets"][_age_bucket(fetched_at, generated_at)] += 1
        total_refs += 1

    sources: List[Dict[str, Any]] = []
    for source_name in sorted(grouped):
        entry = grouped[source_name]
        sources.append(
            {
                "source": source_name,
                "total": int(entry["total"]),
                "aggregator_true": int(entry["aggregator_true"]),
                "aggregator_false": int(entry["aggregator_false"]),
                "distinct_indicator_types": len(entry["indicator_types"]),
                "age_buckets": entry["age_buckets"],
            }
        )

    aggregator_true_pct = (
        float(total_aggregator_true * 100.0 / total_refs) if total_refs else 0.0
    )

    return {
        "generated_at": generated_at.isoformat(),
        "total_refs": int(total_refs),
        "sources": sources,
        "aggregator_true_pct": aggregator_true_pct,
    }


def aggregate_threat_intel_flags(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Compatibility entry point for the service router."""
    return build_aggregator_flag_report(db, now=now)


def get_aggregator_flag_report(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Compatibility entry point for the service router."""
    return build_aggregator_flag_report(db, now=now)


def compute_aggregator_flags(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Compatibility entry point for the service router."""
    return build_aggregator_flag_report(db, now=now)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_session = TestSession()

    fixed_now = datetime(2025, 1, 31, 12, 0, 0)
    rows = [
        ThreatIntelRef(
            id=1,
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            is_aggregator=True,
            source="alpha",
            source_url="https://alpha.example/1",
            fetched_at=fixed_now - timedelta(days=40),
        ),
        ThreatIntelRef(
            id=2,
            indicator_type="domain",
            indicator_value="alpha.example",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            is_aggregator=True,
            source="alpha",
            source_url="https://alpha.example/2",
            fetched_at=fixed_now - timedelta(hours=12),
        ),
        ThreatIntelRef(
            id=3,
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            is_aggregator=True,
            source="alpha",
            source_url="https://alpha.example/3",
            fetched_at=fixed_now - timedelta(days=2),
        ),
        ThreatIntelRef(
            id=4,
            indicator_type="url",
            indicator_value="https://alpha.example/4",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/4",
            fetched_at=fixed_now - timedelta(days=10),
        ),
        ThreatIntelRef(
            id=5,
            indicator_type="domain",
            indicator_value="alpha.example/5",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/5",
            fetched_at=fixed_now - timedelta(days=40),
        ),
        ThreatIntelRef(
            id=6,
            indicator_type="ip",
            indicator_value="198.51.100.1",
            pulse_id="pulse-b",
            pulse_name="Pulse B",
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/1",
            fetched_at=fixed_now - timedelta(hours=6),
        ),
        ThreatIntelRef(
            id=7,
            indicator_type="hash",
            indicator_value="a" * 64,
            pulse_id="pulse-b",
            pulse_name="Pulse B",
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/2",
            fetched_at=fixed_now - timedelta(days=5),
        ),
        ThreatIntelRef(
            id=8,
            indicator_type="ip",
            indicator_value="198.51.100.2",
            pulse_id="pulse-b",
            pulse_name="Pulse B",
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/3",
            fetched_at=fixed_now - timedelta(days=15),
        ),
    ]
    test_session.add_all(rows)
    test_session.commit()

    def override_get_session():
        yield test_session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/threat-intel/aggregator-flags")
    def aggregator_flags(session: Session = Depends(get_session)):
        return build_aggregator_flag_report(session, now=fixed_now)

    response = TestClient(that_app).get("/api/threat-intel/aggregator-flags")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_refs"] == 8
    assert sum(
        1 for source in payload["sources"] if source["aggregator_true"] == 3
    ) == 1
    assert all(
        source["age_buckets"]["30d+"] >= 1
        for source in payload["sources"]
        if source["source"] == "alpha"
    )
    assert sum(
        source["age_buckets"]["30d+"]
        for source in payload["sources"]
        if source["source"] == "beta"
    ) == 0
    assert payload["sources"]
    assert payload["aggregator_true_pct"] == 37.5
    print("PASS")
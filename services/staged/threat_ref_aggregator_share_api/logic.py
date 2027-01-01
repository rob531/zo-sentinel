from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _as_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def compute_aggregator_share(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compute shared-aggregator coverage for recent threat references."""
    if days < 1:
        days = 1

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    aggregator_flag = case(
        (ThreatIntelRef.is_aggregator.is_(True), 1),
        else_=0,
    )

    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count().label("indicators"),
            func.count(func.distinct(ThreatIntelRef.indicator_value)).label(
                "distinct_values"
            ),
            func.count(func.distinct(ThreatIntelRef.pulse_id)).label("distinct_pulses"),
            func.sum(aggregator_flag).label("aggregator_indicators"),
            func.max(ThreatIntelRef.fetched_at).label("newest_fetched_at"),
        )
        .where(ThreatIntelRef.fetched_at >= cutoff)
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()

    by_source = []
    for source, indicators, distinct_values, distinct_pulses, aggregator_indicators, newest in source_rows:
        indicator_count = int(indicators or 0)
        aggregator_count = int(aggregator_indicators or 0)
        by_source.append(
            {
                "source": str(source or "unknown"),
                "indicators": indicator_count,
                "distinct_values": int(distinct_values or 0),
                "distinct_pulses": int(distinct_pulses or 0),
                "aggregator_indicators": aggregator_count,
                "aggregator_share": (
                    float(aggregator_count) / indicator_count
                    if indicator_count
                    else 0.0
                ),
                "newest_fetched_at": _as_iso(newest),
            }
        )

    total_row = db.execute(
        select(
            func.count().label("indicators"),
            func.count(func.distinct(ThreatIntelRef.pulse_id)).label("distinct_pulses"),
            func.sum(aggregator_flag).label("aggregator_indicators"),
        ).where(ThreatIntelRef.fetched_at >= cutoff)
    ).one()

    total_indicators = int(total_row.indicators or 0)
    aggregator_indicators = int(total_row.aggregator_indicators or 0)

    return {
        "days": int(days),
        "total_indicators": total_indicators,
        "aggregator_indicators": aggregator_indicators,
        "aggregator_share": (
            float(aggregator_indicators) / total_indicators
            if total_indicators
            else 0.0
        ),
        "distinct_pulses": int(total_row.distinct_pulses or 0),
        "by_source": by_source,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


get_aggregator_share = compute_aggregator_share
aggregator_share = compute_aggregator_share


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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    test_db = TestSession()
    now = datetime.now(timezone.utc)
    rows = [
        ThreatIntelRef(
            id=1,
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            source="source-a",
            source_url="https://source-a.example/1",
            is_aggregator=True,
            fetched_at=now,
        ),
        ThreatIntelRef(
            id=2,
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            source="source-a",
            source_url="https://source-a.example/2",
            is_aggregator=True,
            fetched_at=now,
        ),
        ThreatIntelRef(
            id=3,
            indicator_type="domain",
            indicator_value="example-one.test",
            pulse_id="pulse-b",
            pulse_name="Pulse B",
            source="source-a",
            source_url="https://source-a.example/3",
            is_aggregator=True,
            fetched_at=now,
        ),
        ThreatIntelRef(
            id=4,
            indicator_type="domain",
            indicator_value="example-two.test",
            pulse_id="pulse-c",
            pulse_name="Pulse C",
            source="source-b",
            source_url="https://source-b.example/1",
            is_aggregator=True,
            fetched_at=now,
        ),
        ThreatIntelRef(
            id=5,
            indicator_type="url",
            indicator_value="https://first-party.test/item",
            pulse_id="pulse-d",
            pulse_name="Pulse D",
            source="source-b",
            source_url="https://source-b.example/2",
            is_aggregator=False,
            fetched_at=now,
        ),
        ThreatIntelRef(
            id=6,
            indicator_type="url",
            indicator_value="https://first-party.test/other",
            pulse_id="pulse-e",
            pulse_name="Pulse E",
            source="source-b",
            source_url="https://source-b.example/3",
            is_aggregator=False,
            fetched_at=now,
        ),
    ]
    test_db.add_all(rows)
    test_db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/threat-intel/aggregator-share")
    def aggregator_share_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ):
        return compute_aggregator_share(db, days)

    response = TestClient(test_app).get(
        "/api/threat-intel/aggregator-share", params={"days": 30}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_indicators"] == 6
    assert payload["aggregator_indicators"] == 4
    assert abs(payload["aggregator_share"] - 4 / 6) < 1e-6
    assert len(payload["by_source"]) == 2
    print("PASS")
"""Data and computation layer for threat-intel indicator pulse fanout."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def indicator_pulse_fanout(db: Session) -> Dict[str, Any]:
    """Return each indicator's distinct-pulse corroboration summary."""
    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.indicator_value,
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.fetched_at,
        )
    ).all()

    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for indicator_type, indicator_value, pulse_id, is_aggregator, fetched_at in rows:
        key = (str(indicator_type or ""), str(indicator_value or ""))
        item = grouped.setdefault(
            key,
            {
                "pulse_ids": set(),
                "is_aggregator": False,
                "first_fetched": None,
                "last_fetched": None,
            },
        )
        item["pulse_ids"].add(str(pulse_id))
        item["is_aggregator"] = item["is_aggregator"] or bool(is_aggregator)

        if fetched_at is not None:
            if item["first_fetched"] is None or fetched_at < item["first_fetched"]:
                item["first_fetched"] = fetched_at
            if item["last_fetched"] is None or fetched_at > item["last_fetched"]:
                item["last_fetched"] = fetched_at

    indicators: List[Dict[str, Any]] = []
    for (indicator_type, indicator_value), item in sorted(grouped.items()):
        pulse_ids: Set[str] = item["pulse_ids"]
        indicators.append(
            {
                "indicator_type": indicator_type,
                "indicator_value": indicator_value,
                "pulse_count": len(pulse_ids),
                "pulse_ids": sorted(pulse_ids),
                "is_aggregator": bool(item["is_aggregator"]),
                "first_fetched": item["first_fetched"],
                "last_fetched": item["last_fetched"],
            }
        )

    return {
        "indicators": indicators,
        "total_refs": len(rows),
        "multi_pulse_count": sum(
            1 for indicator in indicators if indicator["pulse_count"] > 1
        ),
    }


def compute_indicator_pulse_fanout(db: Session) -> Dict[str, Any]:
    return indicator_pulse_fanout(db)


def get_indicator_pulse_fanout(db: Session) -> Dict[str, Any]:
    return indicator_pulse_fanout(db)


if __name__ == "__main__":
    from datetime import timezone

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
    test_db.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="ipv4",
                indicator_value="192.0.2.10",
                pulse_id="pulse-1",
                pulse_name="First pulse",
                source="cert-feed",
                source_url="https://example.test/1",
                is_aggregator=False,
                fetched_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="ipv4",
                indicator_value="192.0.2.10",
                pulse_id="pulse-2",
                pulse_name="Second pulse",
                source="peer-feed",
                source_url="https://example.test/2",
                is_aggregator=True,
                fetched_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-3",
                pulse_name="Third pulse",
                source="cert-feed",
                source_url="https://example.test/3",
                is_aggregator=False,
                fetched_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                id=4,
                indicator_type="hash",
                indicator_value="abc123",
                pulse_id="pulse-4",
                pulse_name="Fourth pulse",
                source="file-feed",
                source_url="https://example.test/4",
                is_aggregator=False,
                fetched_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/intel/indicator-pulse-fanout")
    def read_indicator_pulse_fanout(db: Session = Depends(get_session)):
        return indicator_pulse_fanout(db)

    with TestClient(that_app) as client:
        response = client.get("/api/intel/indicator-pulse-fanout")
        assert response.status_code == 200
        payload = response.json()
        assert payload["multi_pulse_count"] == 1
        repeated = next(
            indicator
            for indicator in payload["indicators"]
            if indicator["indicator_value"] == "192.0.2.10"
        )
        assert repeated["pulse_count"] == 2

    test_db.close()
    test_engine.dispose()
    print("PASS")
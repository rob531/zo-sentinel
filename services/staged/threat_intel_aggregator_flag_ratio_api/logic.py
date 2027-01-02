"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def compute_aggregator_ratio(db: Session) -> Dict[str, Any]:
    """Compute aggregator coverage for threat-intelligence references."""
    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            ThreatIntelRef.is_aggregator,
        )
    ).all()

    by_type: Dict[str, Dict[str, Any]] = {}
    by_pulse: Dict[tuple[Any, str], Dict[str, Any]] = {}
    total = 0
    aggregator = 0

    for indicator_type, pulse_id, pulse_name, is_aggregator in rows:
        is_aggregator = bool(is_aggregator)
        total += 1
        aggregator += int(is_aggregator)

        type_name = indicator_type or "unknown"
        type_entry = by_type.setdefault(
            type_name,
            {
                "indicator_type": type_name,
                "total": 0,
                "aggregator": 0,
                "aggregator_share": 0.0,
            },
        )
        type_entry["total"] += 1
        type_entry["aggregator"] += int(is_aggregator)

        pulse_key = (pulse_id, pulse_name or "unknown")
        pulse_entry = by_pulse.setdefault(
            pulse_key,
            {
                "pulse_name": pulse_name or "unknown",
                "pulse_id": pulse_id,
                "count": 0,
                "aggregator_count": 0,
            },
        )
        pulse_entry["count"] += 1
        pulse_entry["aggregator_count"] += int(is_aggregator)

    for entry in by_type.values():
        entry["aggregator_share"] = (
            entry["aggregator"] / entry["total"] if entry["total"] else 0.0
        )

    top_pulses = sorted(
        by_pulse.values(),
        key=lambda entry: (-entry["count"], str(entry["pulse_name"]), str(entry["pulse_id"])),
    )[:10]

    return {
        "by_indicator_type": sorted(
            by_type.values(),
            key=lambda entry: (-entry["total"], str(entry["indicator_type"])),
        ),
        "totals": {
            "total": total,
            "aggregator": aggregator,
            "aggregator_share": aggregator / total if total else 0.0,
        },
        "top_pulses": top_pulses,
    }


get_aggregator_ratio = compute_aggregator_ratio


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

    db = TestingSession()
    db.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Repeated Pulse",
                is_aggregator=True,
                source="test",
                source_url="https://example.test/1",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-1",
                pulse_name="Repeated Pulse",
                is_aggregator=True,
                source="test",
                source_url="https://example.test/2",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-2",
                pulse_name="Other Pulse",
                is_aggregator=False,
                source="test",
                source_url="https://example.test/3",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-3",
                pulse_name="Third Pulse",
                is_aggregator=False,
                source="test",
                source_url="https://example.test/4",
            ),
        ]
    )
    db.commit()
    db.close()

    self_test_app = FastAPI()

    def override_get_session():
        test_db = TestingSession()
        try:
            yield test_db
        finally:
            test_db.close()

    self_test_app.dependency_overrides[get_session] = override_get_session

    @self_test_app.get("/api/threat-intel/aggregator-ratio")
    def aggregator_ratio_endpoint(db: Session = Depends(get_session)):
        return compute_aggregator_ratio(db)

    response = TestClient(self_test_app).get("/api/threat-intel/aggregator-ratio")
    payload = response.json()
    assert response.status_code == 200
    assert payload["totals"]["total"] == 4
    assert payload["totals"]["aggregator"] == 2
    assert any(entry["aggregator"] == 2 for entry in payload["by_indicator_type"])
    assert any(
        pulse["pulse_name"] == "Repeated Pulse" and pulse["count"] == 2
        for pulse in payload["top_pulses"]
    )
    print("PASS")
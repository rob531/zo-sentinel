"""Logic for the threat-intel aggregator indicator mix service."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def aggregator_indicator_mix(db: Session) -> List[Dict[str, object]]:
    """Return indicator counts split by aggregator status and source."""
    aggregator_count = func.sum(
        case((ThreatIntelRef.is_aggregator.is_(True), 1), else_=0)
    )
    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.source,
            func.count().label("total"),
            aggregator_count.label("aggregator"),
        )
        .group_by(ThreatIntelRef.indicator_type, ThreatIntelRef.source)
        .order_by(ThreatIntelRef.indicator_type, ThreatIntelRef.source)
    ).all()

    breakdown: Dict[str, Dict[str, object]] = {}
    for indicator_type, source, total, aggregator in rows:
        entry = breakdown.setdefault(
            indicator_type,
            {
                "indicator_type": indicator_type,
                "total": 0,
                "aggregator": 0,
                "non_aggregator": 0,
                "distinct_sources": 0,
                "top_sources": [],
            },
        )
        entry["total"] = int(entry["total"]) + int(total)
        entry["aggregator"] = int(entry["aggregator"]) + int(aggregator or 0)

        source_counts = entry["top_sources"]
        source_counts.append({"source": source, "count": int(total)})

    for entry in breakdown.values():
        entry["non_aggregator"] = int(entry["total"]) - int(entry["aggregator"])
        source_counts = entry["top_sources"]
        source_counts.sort(key=lambda item: (-int(item["count"]), str(item["source"] or "")))
        entry["distinct_sources"] = len(source_counts)
        entry["top_sources"] = source_counts

    return list(breakdown.values())


def get_indicator_mix(db: Session) -> List[Dict[str, object]]:
    """Compatibility alias for the aggregator indicator mix computation."""
    return aggregator_indicator_mix(db)


def get_aggregator_mix(db: Session) -> List[Dict[str, object]]:
    """Compatibility alias for the aggregator indicator mix computation."""
    return aggregator_indicator_mix(db)


def build_indicator_mix(db: Session) -> List[Dict[str, object]]:
    """Compatibility alias for the aggregator indicator mix computation."""
    return aggregator_indicator_mix(db)


def threat_intel_aggregator_indicator_mix(
    db: Session,
) -> List[Dict[str, object]]:
    """Compatibility alias for the aggregator indicator mix computation."""
    return aggregator_indicator_mix(db)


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
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as db:
        db.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-1",
                    pulse_name="Pulse 1",
                    source="alpha",
                    source_url="https://alpha.example/ip/192.0.2.1",
                    is_aggregator=True,
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="pulse-1",
                    pulse_name="Pulse 1",
                    source="alpha",
                    source_url="https://alpha.example/ip/192.0.2.2",
                    is_aggregator=False,
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.3",
                    pulse_id="pulse-2",
                    pulse_name="Pulse 2",
                    source="beta",
                    source_url="https://beta.example/ip/192.0.2.3",
                    is_aggregator=False,
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-2",
                    pulse_name="Pulse 2",
                    source="alpha",
                    source_url="https://alpha.example/domain/example.test",
                    is_aggregator=True,
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="other.test",
                    pulse_id="pulse-3",
                    pulse_name="Pulse 3",
                    source="beta",
                    source_url="https://beta.example/domain/other.test",
                    is_aggregator=False,
                ),
                ThreatIntelRef(
                    indicator_type="url",
                    indicator_value="https://url.test/path",
                    pulse_id="pulse-3",
                    pulse_name="Pulse 3",
                    source="alpha",
                    source_url="https://alpha.example/url",
                    is_aggregator=False,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/aggregator-mix")
    def read_aggregator_mix(db: Session = Depends(get_session)):
        return aggregator_indicator_mix(db)

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/threat-intel/aggregator-mix")
    assert response.status_code == 200
    payload = response.json()
    indicator_types = {item["indicator_type"] for item in payload}
    assert {"ip", "domain", "url"}.issubset(indicator_types)

    by_type = {item["indicator_type"]: item for item in payload}
    for item in by_type.values():
        assert item["aggregator"] + item["non_aggregator"] == item["total"]

    assert by_type["ip"]["total"] == 3
    assert by_type["ip"]["aggregator"] == 1
    assert by_type["ip"]["non_aggregator"] == 2
    assert by_type["ip"]["distinct_sources"] == 2
    assert by_type["ip"]["top_sources"][0] == {"source": "alpha", "count": 2}

    print("PASS")
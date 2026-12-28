from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _serialize_pulse_created(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def pulse_cardinality(db: Session) -> Dict[str, Any]:
    """Compute threat-intelligence pulse cardinality from the real data layer."""
    total_refs = int(
        db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar_one()
    )

    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(),
            func.count(func.distinct(ThreatIntelRef.pulse_id)),
            func.count(func.distinct(ThreatIntelRef.indicator_value)),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()

    sources: List[Dict[str, Any]] = [
        {
            "source": source,
            "refs": int(refs),
            "distinct_pulses": int(distinct_pulses),
            "distinct_indicators": int(distinct_indicators),
        }
        for source, refs, distinct_pulses, distinct_indicators in source_rows
    ]

    indicator_rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            func.count(),
            func.count(func.distinct(ThreatIntelRef.indicator_value)),
        )
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.indicator_type)
    ).all()

    indicator_types: List[Dict[str, Any]] = [
        {
            "indicator_type": indicator_type,
            "refs": int(refs),
            "distinct_values": int(distinct_values),
        }
        for indicator_type, refs, distinct_values in indicator_rows
    ]

    shared_pulse_ids = list(
        db.execute(
            select(ThreatIntelRef.pulse_id)
            .group_by(ThreatIntelRef.pulse_id)
            .having(func.count(func.distinct(ThreatIntelRef.source)) > 1)
            .order_by(ThreatIntelRef.pulse_id)
        ).scalars()
    )

    shared_pulses: List[Dict[str, Any]] = []
    if shared_pulse_ids:
        source_rows = db.execute(
            select(ThreatIntelRef.pulse_id, ThreatIntelRef.source)
            .where(ThreatIntelRef.pulse_id.in_(shared_pulse_ids))
            .order_by(ThreatIntelRef.pulse_id, ThreatIntelRef.source)
        ).all()
        sources_by_pulse: Dict[Any, set[str]] = {}
        for pulse_id, source in source_rows:
            sources_by_pulse.setdefault(pulse_id, set()).add(source)
        shared_pulses = [
            {"pulse_id": pulse_id, "sources": sorted(sources_by_pulse[pulse_id])}
            for pulse_id in shared_pulse_ids
        ]

    oldest, newest = db.execute(
        select(func.min(ThreatIntelRef.pulse_created), func.max(ThreatIntelRef.pulse_created))
    ).one()

    return {
        "total_refs": total_refs,
        "sources": sources,
        "indicator_types": indicator_types,
        "shared_pulses": shared_pulses,
        "pulse_age": {
            "oldest": _serialize_pulse_created(oldest),
            "newest": _serialize_pulse_created(newest),
        },
    }


compute_pulse_cardinality = pulse_cardinality


def _self_test() -> None:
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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    rows = [
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-shared",
            pulse_name="Shared pulse",
            pulse_created=datetime(2024, 1, 1, 12, 0, 0),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/1",
            fetched_at=datetime(2024, 1, 2, 12, 0, 0),
        ),
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-shared",
            pulse_name="Shared pulse",
            pulse_created=datetime(2024, 1, 1, 12, 0, 0),
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/1",
            fetched_at=datetime(2024, 1, 2, 12, 0, 0),
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="one.example",
            pulse_id="pulse-alpha",
            pulse_name="Alpha pulse",
            pulse_created=datetime(2024, 2, 1, 12, 0, 0),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/2",
            fetched_at=datetime(2024, 2, 2, 12, 0, 0),
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="two.example",
            pulse_id="pulse-alpha-2",
            pulse_name="Alpha pulse 2",
            pulse_created=datetime(2024, 3, 1, 12, 0, 0),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/3",
            fetched_at=datetime(2024, 3, 2, 12, 0, 0),
        ),
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://three.example/path",
            pulse_id="pulse-beta",
            pulse_name="Beta pulse",
            pulse_created=datetime(2024, 4, 1, 12, 0, 0),
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/2",
            fetched_at=datetime(2024, 4, 2, 12, 0, 0),
        ),
    ]

    with SessionLocal() as session:
        session.add_all(rows)
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/threat-intel/pulse-cardinality")
    def endpoint(db: Session = Depends(get_session)):
        return pulse_cardinality(db)

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/pulse-cardinality")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_refs"] == 5
        assert len(payload["sources"]) == 2
        assert len(payload["shared_pulses"]) == 1
        assert len(payload["shared_pulses"][0]["sources"]) == 2
        assert sum(item["refs"] for item in payload["indicator_types"]) == 5

    print("PASS")


if __name__ == "__main__":
    _self_test()
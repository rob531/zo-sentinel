"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def get_aggregator_flag_mix(db: Session) -> Dict[str, Any]:
    """Return threat-intel counts and top indicator types by aggregator flag."""
    group_rows = db.execute(
        select(ThreatIntelRef.is_aggregator, func.count())
        .group_by(ThreatIntelRef.is_aggregator)
    ).all()

    type_rows = db.execute(
        select(
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.indicator_type,
            func.count(),
        )
        .group_by(ThreatIntelRef.is_aggregator, ThreatIntelRef.indicator_type)
        .order_by(
            ThreatIntelRef.is_aggregator,
            func.count().desc(),
            ThreatIntelRef.indicator_type,
        )
    ).all()

    total = sum(int(count) for _, count in group_rows)
    top_types: Dict[bool, List[Dict[str, Any]]] = {}
    for is_aggregator, indicator_type, count in type_rows:
        top_types.setdefault(bool(is_aggregator), []).append(
            {
                "indicator_type": str(indicator_type),
                "count": int(count),
            }
        )

    groups: List[Dict[str, Any]] = []
    for is_aggregator, count in sorted(group_rows, key=lambda row: bool(row[0])):
        count = int(count)
        groups.append(
            {
                "is_aggregator": bool(is_aggregator),
                "count": count,
                "pct": float(count * 100 / total) if total else 0.0,
                "top_types": top_types.get(bool(is_aggregator), []),
            }
        )

    return {"total": total, "groups": groups}


def aggregator_flag_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service computation."""
    return get_aggregator_flag_mix(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    TestingSession = sessionmaker(bind=engine)
    test_db = TestingSession()

    rows = [
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Pulse 1",
            is_aggregator=False,
            source="direct",
            source_url="https://example.test/1",
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.test",
            pulse_id="pulse-2",
            pulse_name="Pulse 2",
            is_aggregator=False,
            source="direct",
            source_url="https://example.test/2",
        ),
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-3",
            pulse_name="Pulse 3",
            is_aggregator=False,
            source="direct",
            source_url="https://example.test/3",
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="aggregator.test",
            pulse_id="pulse-4",
            pulse_name="Pulse 4",
            is_aggregator=True,
            source="aggregator",
            source_url="https://example.test/4",
        ),
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://aggregator.test/path",
            pulse_id="pulse-5",
            pulse_name="Pulse 5",
            is_aggregator=True,
            source="aggregator",
            source_url="https://example.test/5",
        ),
    ]
    test_db.add_all(rows)
    test_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/threat-intel/aggregator-flag-mix")
    def flag_mix(db: Session = Depends(get_session)):
        return get_aggregator_flag_mix(db)

    that_app.dependency_overrides[get_session] = lambda: test_db
    response = TestClient(that_app).get("/api/threat-intel/aggregator-flag-mix")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["groups"]) == 2
    assert next(
        group for group in payload["groups"] if group["is_aggregator"] is False
    )["count"] == 3
    assert next(
        group for group in payload["groups"] if group["is_aggregator"] is True
    )["count"] == 2
    print("PASS")
    test_db.close()
    engine.dispose()
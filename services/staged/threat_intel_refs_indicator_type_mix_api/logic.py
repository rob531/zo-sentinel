"""logic.py -- the service's data/computation layer (one concern, one file).

Provides a read-only summary of indicator_type distribution from the real
ThreatIntelRef application model.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def compute_indicator_type_mix(db_session: Session, limit: int = 50) -> Dict[str, Any]:
    """Return the indicator_type distribution for threat_intel_refs."""
    total = int(
        db_session.execute(
            select(func.count()).select_from(ThreatIntelRef)
        ).scalar_one()
    )

    rows = db_session.execute(
        select(
            ThreatIntelRef.indicator_type,
            func.count(ThreatIntelRef.id).label("bucket_count"),
        )
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(
            func.count(ThreatIntelRef.id).desc(),
            ThreatIntelRef.indicator_type.asc(),
        )
    ).all()

    distinct = len(rows)
    mix = [
        {
            "indicator_type": indicator_type or "unknown",
            "count": int(count),
            "pct": float(int(count) * 100.0 / total) if total else 0.0,
        }
        for indicator_type, count in rows[: max(0, int(limit))]
    ]

    return {
        "total": total,
        "distinct": distinct,
        "mix": mix,
    }


if __name__ == "__main__":
    from fastapi import FastAPI, Depends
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
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id=1,
                source="test",
                source_url="https://example.test/1",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id=1,
                source="test",
                source_url="https://example.test/2",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id=2,
                source="test",
                source_url="https://example.test/3",
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://example.test/path",
                pulse_id=3,
                source="test",
                source_url="https://example.test/4",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/indicator-type-mix")
    def indicator_type_mix(
        db_session: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return compute_indicator_type_mix(db_session)

    test_app.dependency_overrides[get_session] = lambda: test_db

    response = TestClient(test_app).get("/api/threat-intel/indicator-type-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["mix"][0]["count"] == 2
    assert payload["mix"][0]["pct"] == 50.0

    test_db.close()
    test_engine.dispose()
    print("PASS")
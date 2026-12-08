"""logic.py -- the threat intel indicator index data/computation layer."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def get_threat_intel_indicators(
    db: Session,
    indicator_type: Optional[str] = None,
    q: Optional[str] = None,
    days: int = 90,
) -> Dict[str, Any]:
    """Return a filtered threat intelligence indicator index."""
    filters = []

    if indicator_type:
        filters.append(ThreatIntelRef.indicator_type == indicator_type)

    if q:
        query = q.lower()
        filters.append(
            or_(
                func.lower(ThreatIntelRef.indicator_value).like(
                    "%" + query + "%"
                ),
                func.lower(ThreatIntelRef.pulse_name).like("%" + query + "%"),
            )
        )

    if days is not None:
        cutoff = datetime.utcnow() - timedelta(days=days)
        filters.append(ThreatIntelRef.fetched_at >= cutoff)

    total = int(
        db.execute(
            select(func.count())
            .select_from(ThreatIntelRef)
            .where(*filters)
        ).scalar_one()
    )

    type_rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            func.count(),
            func.count(func.distinct(ThreatIntelRef.pulse_id)),
        )
        .where(*filters)
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.indicator_type)
    ).all()

    by_type = [
        {
            "indicator_type": row[0],
            "count": int(row[1]),
            "pulses": int(row[2]),
        }
        for row in type_rows
    ]

    rows = db.execute(
        select(ThreatIntelRef)
        .where(*filters)
        .order_by(
            ThreatIntelRef.fetched_at.desc(),
            ThreatIntelRef.id.desc(),
        )
        .limit(50)
    ).scalars().all()

    items = [
        {
            "id": row.id,
            "indicator_type": row.indicator_type,
            "indicator_value": row.indicator_value,
            "pulse_name": row.pulse_name,
            "source": row.source,
            "is_aggregator": row.is_aggregator,
            "fetched_at": row.fetched_at,
        }
        for row in rows
    ]

    return {
        "days": days,
        "filters": {
            "indicator_type": indicator_type,
            "q": q,
        },
        "total": total,
        "by_type": by_type,
        "items": items,
    }


def list_threat_intel_indicators(
    db: Session,
    indicator_type: Optional[str] = None,
    q: Optional[str] = None,
    days: int = 90,
) -> Dict[str, Any]:
    """Compatibility alias for callers using the list-oriented name."""
    return get_threat_intel_indicators(db, indicator_type, q, days)


def get_threat_intel_indicator_index(
    db: Session,
    indicator_type: Optional[str] = None,
    q: Optional[str] = None,
    days: int = 90,
) -> Dict[str, Any]:
    """Compatibility alias for callers using the index-oriented name."""
    return get_threat_intel_indicators(db, indicator_type, q, days)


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

    now = datetime.utcnow()
    with TestSession() as db:
        db.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.10",
                    pulse_id="pulse-ip",
                    pulse_name="Example IP pulse",
                    source="example",
                    source_url="https://example.test/ip",
                    fetched_at=now,
                    is_aggregator=False,
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-domain",
                    pulse_name="Example domain pulse",
                    source="example",
                    source_url="https://example.test/domain",
                    fetched_at=now,
                    is_aggregator=False,
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="malicious.test",
                    pulse_id="pulse-domain",
                    pulse_name="Example domain pulse",
                    source="example",
                    source_url="https://example.test/domain",
                    fetched_at=now,
                    is_aggregator=True,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/threat-intel/indicators")
    def threat_intel_indicators(
        indicator_type: Optional[str] = None,
        q: Optional[str] = None,
        days: int = 90,
        db: Session = Depends(get_session),
    ):
        return get_threat_intel_indicators(db, indicator_type, q, days)

    client = TestClient(test_app)
    response = client.get("/api/threat-intel/indicators")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert sum(item["count"] for item in payload["by_type"]) == 3

    filtered = client.get(
        "/api/threat-intel/indicators",
        params={"indicator_type": "domain"},
    )
    assert filtered.status_code == 200
    filtered_payload = filtered.json()
    assert filtered_payload["total"] == 2
    assert all(
        item["indicator_type"] == "domain"
        for item in filtered_payload["items"]
    )

    print("PASS")
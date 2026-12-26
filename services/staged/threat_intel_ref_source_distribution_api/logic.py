"""Logic for threat intelligence reference source distribution."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def source_distribution(
    db: Session,
    top_n: int = 10,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Return source row counts and distinct indicator/pulse counts."""
    if limit is not None:
        top_n = limit

    count_expression = func.count(ThreatIntelRef.id)
    rows = db.execute(
        select(
            ThreatIntelRef.source,
            count_expression.label("ref_count"),
            func.count(func.distinct(ThreatIntelRef.indicator_value)).label(
                "indicator_count"
            ),
            func.count(func.distinct(ThreatIntelRef.pulse_id)).label("pulse_count"),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(count_expression.desc(), ThreatIntelRef.source.asc())
    ).all()

    selected_rows: List[Dict[str, Any]] = []
    if top_n > 0:
        for source, ref_count, indicator_count, pulse_count in rows[:top_n]:
            selected_rows.append(
                {
                    "source": source,
                    "ref_count": int(ref_count),
                    "indicator_count": int(indicator_count),
                    "pulse_count": int(pulse_count),
                }
            )

    total_sources = int(
        db.execute(
            select(func.count(func.distinct(ThreatIntelRef.source)))
        ).scalar_one()
    )
    total_refs = int(
        db.execute(select(func.count(ThreatIntelRef.id))).scalar_one()
    )

    return {
        "sources": selected_rows,
        "total_sources": total_sources,
        "total_refs": total_refs,
    }


def get_source_distribution(
    db: Session,
    top_n: int = 10,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    return source_distribution(db, top_n=top_n, limit=limit)


def compute_source_distribution(
    db: Session,
    top_n: int = 10,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    return source_distribution(db, top_n=top_n, limit=limit)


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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-1",
                    pulse_name="Pulse One",
                    source="otx",
                    source_url="https://otx.example/1",
                    is_aggregator=True,
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.com",
                    pulse_id="pulse-1",
                    pulse_name="Pulse One",
                    source="otx",
                    source_url="https://otx.example/2",
                    is_aggregator=False,
                ),
                ThreatIntelRef(
                    indicator_type="url",
                    indicator_value="https://example.org/a",
                    pulse_id="pulse-2",
                    pulse_name="Pulse Two",
                    source="misp",
                    source_url="https://misp.example/1",
                    is_aggregator=False,
                ),
                ThreatIntelRef(
                    indicator_type="hash",
                    indicator_value="abc123",
                    pulse_id="pulse-3",
                    pulse_name="Pulse Three",
                    source="internal",
                    source_url="https://internal.example/1",
                    is_aggregator=False,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/threat-intel/refs/source-distribution")
    def source_distribution_endpoint(db: Session = Depends(get_session)):
        return source_distribution(db, top_n=10)

    response = TestClient(test_app).get(
        "/api/threat-intel/refs/source-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["sources"]) == 3
    otx = next(item for item in payload["sources"] if item["source"] == "otx")
    assert otx["ref_count"] == 2
    assert otx["indicator_count"] == 2
    assert otx["pulse_count"] == 1
    assert payload["total_sources"] == 3
    assert payload["total_refs"] == 4

    print("PASS")
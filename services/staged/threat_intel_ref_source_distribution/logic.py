"""Data and computation layer for threat intelligence source distribution."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

router = APIRouter(prefix="/api")


def source_distribution(db: Session) -> Dict[str, object]:
    """Return aggregate threat-intelligence reference statistics."""
    source = func.coalesce(ThreatIntelRef.source, "unknown").label("source")
    aggregator_count = func.sum(
        case((ThreatIntelRef.is_aggregator.is_(True), 1), else_=0)
    ).label("aggregator_count")

    source_rows = db.execute(
        select(
            source,
            func.count().label("ref_count"),
            aggregator_count,
            func.count(func.distinct(ThreatIntelRef.pulse_id)).label("distinct_pulses"),
            func.min(ThreatIntelRef.fetched_at).label("oldest_fetched_at"),
            func.max(ThreatIntelRef.fetched_at).label("newest_fetched_at"),
        )
        .group_by(source)
        .order_by(source)
    ).all()

    indicator_rows = db.execute(
        select(
            ThreatIntelRef.indicator_type.label("indicator_type"),
            func.count().label("count"),
        )
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.indicator_type)
    ).all()

    by_source = [
        {
            "source": row.source,
            "ref_count": int(row.ref_count),
            "aggregator_count": int(row.aggregator_count or 0),
            "distinct_pulses": int(row.distinct_pulses),
            "oldest_fetched_at": row.oldest_fetched_at,
            "newest_fetched_at": row.newest_fetched_at,
        }
        for row in source_rows
    ]

    by_indicator_type = [
        {
            "indicator_type": row.indicator_type,
            "count": int(row.count),
        }
        for row in indicator_rows
    ]

    total = db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar_one()

    return {
        "total": int(total),
        "by_source": by_source,
        "by_indicator_type": by_indicator_type,
    }


get_source_distribution = source_distribution


@router.get("/threat-intel/source-distribution")
def source_distribution_endpoint(db: Session = Depends(get_session)):
    return source_distribution(db)


def _self_test() -> None:
    from fastapi import FastAPI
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
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    rows = [
        (1, "ip", "192.0.2.1", 101, "alpha", "https://alpha.example/1", True),
        (2, "domain", "example-one.test", 101, "alpha", "https://alpha.example/2", True),
        (3, "ip", "192.0.2.3", 102, "alpha", "https://alpha.example/3", False),
        (4, "domain", "example-two.test", 201, "beta", "https://beta.example/1", True),
        (5, "url", "https://example-three.test", 202, "beta", "https://beta.example/2", False),
        (6, "ip", "192.0.2.6", 301, "gamma", "https://gamma.example/1", False),
    ]

    with session_factory() as db:
        for identifier, indicator_type, indicator_value, pulse_id, source, source_url, is_aggregator in rows:
            db.add(
                ThreatIntelRef(
                    id=identifier,
                    indicator_type=indicator_type,
                    indicator_value=indicator_value,
                    pulse_id=pulse_id,
                    source=source,
                    source_url=source_url,
                    is_aggregator=is_aggregator,
                    fetched_at=datetime.now(timezone.utc),
                )
            )
        db.commit()

    def override_get_session():
        with session_factory() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/threat-intel/source-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 6
    assert len(payload["by_source"]) == 3
    alpha = next(item for item in payload["by_source"] if item["source"] == "alpha")
    assert alpha["aggregator_count"] == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()
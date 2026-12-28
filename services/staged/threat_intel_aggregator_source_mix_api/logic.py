"""logic.py -- threat intel source-mix service logic.

Read-only computation over the real threat_intel_refs table (app.db/app.models).
Aggregator vs direct feed coverage by source and indicator type.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


class SourceBreakdown(BaseModel):
    source: str
    count: int
    aggregator_count: int


class IndicatorTypeBreakdown(BaseModel):
    indicator_type: str
    count: int


class SourceMixResponse(BaseModel):
    total: int
    aggregator_count: int
    direct_count: int
    aggregator_pct: float
    by_source: List[SourceBreakdown]
    by_indicator_type: List[IndicatorTypeBreakdown]
    stalest_fetched_at: Optional[str]
    generated_at: str


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return str(value)


def _agg_flag() -> Any:
    """Null-safe aggregator flag: NULL is_aggregator counts as 0 (direct)."""
    return case((ThreatIntelRef.is_aggregator == True, 1), else_=0)  # noqa: E712


def source_mix(db: Session) -> Dict[str, Any]:
    """Aggregator/direct split of threat intel refs, by source and indicator type."""
    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(),
            func.sum(_agg_flag()),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(func.count().desc(), ThreatIntelRef.source.asc())
    ).all()

    by_source: List[Dict[str, Any]] = []
    total = 0
    aggregator_count = 0
    for source, count, agg in source_rows:
        agg_int = int(agg or 0)
        by_source.append(
            {
                "source": source or "unknown",
                "count": int(count),
                "aggregator_count": agg_int,
            }
        )
        total += int(count)
        aggregator_count += agg_int

    type_rows = db.execute(
        select(ThreatIntelRef.indicator_type, func.count())
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(func.count().desc(), ThreatIntelRef.indicator_type.asc())
    ).all()

    by_indicator_type = [
        {"indicator_type": itype or "unknown", "count": int(count)}
        for itype, count in type_rows
    ]

    stalest = db.execute(select(func.min(ThreatIntelRef.fetched_at))).scalar()

    direct_count = total - aggregator_count
    aggregator_pct = round((aggregator_count / total) * 100.0, 2) if total else 0.0

    return {
        "total": total,
        "aggregator_count": aggregator_count,
        "direct_count": direct_count,
        "aggregator_pct": float(aggregator_pct),
        "by_source": by_source,
        "by_indicator_type": by_indicator_type,
        "stalest_fetched_at": _iso(stalest),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _build_app() -> FastAPI:
    that_app = FastAPI()

    @that_app.get("/api/threat-intel/source-mix", response_model=SourceMixResponse)
    def read_source_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return source_mix(db)

    return that_app


def _self_test() -> None:
    from datetime import datetime as _dt

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        ThreatIntelRef.__table__.create(engine)
    except Exception:
        ThreatIntelRef.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()
    try:
        db.add(
            ThreatIntelRef(
                indicator_type="ipv4",
                indicator_value="1.2.3.4",
                pulse_id="p1",
                pulse_name="Pulse One",
                source="aggregator_feed",
                source_url="http://agg/1",
                is_aggregator=True,
                fetched_at=_dt(2024, 1, 1, 0, 0, 0),
            )
        )
        db.add(
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="evil.example",
                pulse_id="p2",
                pulse_name="Pulse Two",
                source="direct_feed",
                source_url="http://direct/2",
                is_aggregator=False,
                fetched_at=_dt(2024, 1, 2, 0, 0, 0),
            )
        )
        db.add(
            ThreatIntelRef(
                indicator_type="ipv4",
                indicator_value="5.6.7.8",
                pulse_id="p3",
                pulse_name="Pulse Three",
                source="direct_feed",
                source_url="http://direct/3",
                is_aggregator=False,
                fetched_at=_dt(2024, 1, 3, 0, 0, 0),
            )
        )
        db.commit()
    finally:
        db.close()

    that_app = _build_app()
    that_app.dependency_overrides[get_session] = lambda: SessionLocal()
    client = TestClient(that_app)
    resp = client.get("/api/threat-intel/source-mix")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["total"] == 3, data
    assert data["aggregator_count"] == 1, data
    assert data["direct_count"] == 2, data
    assert len(data["by_source"]) == 2, data
    assert data["stalest_fetched_at"] is not None, data
    assert data["generated_at"], data
    print("PASS")


if __name__ == "__main__":
    _self_test()
"""Logic for the server registry assessment-lag service."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = (
    ("never_assessed", None, None),
    ("fresh", 0, 24),
    ("aging", 24, 72),
    ("stale", 72, 168),
    ("very_stale", 168, 336),
    ("expired", 336, None),
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_hours(value: Optional[datetime], now: datetime) -> Optional[float]:
    if value is None:
        return None
    age = (_as_utc(now) - _as_utc(value)).total_seconds() / 3600.0
    return max(0.0, age)


def _band_for_age(age: Optional[float]) -> str:
    if age is None:
        return "never_assessed"
    if age < 24:
        return "fresh"
    if age < 72:
        return "aging"
    if age < 168:
        return "stale"
    if age < 336:
        return "very_stale"
    return "expired"


def assessment_lag(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """Return assessment-age bands and per-source median age for registry servers."""
    statement = select(
        McpServerRegistry.server_id,
        McpServerRegistry.registry_source,
        McpServerRegistry.last_assessed,
    )
    if source is not None:
        statement = statement.where(McpServerRegistry.registry_source == source)

    rows = db.execute(statement).all()
    now = _utc_now()

    band_counts = {name: 0 for name, _, _ in _BANDS}
    source_ages: Dict[str, List[float]] = {}
    source_never_assessed: Dict[str, int] = {}
    source_totals: Dict[str, int] = {}

    for _server_id, registry_source, last_assessed in rows:
        source_name = registry_source or "unknown"
        age = _age_hours(last_assessed, now)
        band_counts[_band_for_age(age)] += 1
        source_totals[source_name] = source_totals.get(source_name, 0) + 1
        if age is None:
            source_never_assessed[source_name] = (
                source_never_assessed.get(source_name, 0) + 1
            )
        else:
            source_ages.setdefault(source_name, []).append(age)

    by_source = []
    for source_name in sorted(source_totals):
        ages = source_ages.get(source_name, [])
        by_source.append(
            {
                "source": source_name,
                "total": source_totals[source_name],
                "never_assessed": source_never_assessed.get(source_name, 0),
                "median_age_hours": median(ages) if ages else None,
            }
        )

    bands = []
    for name, min_hours, max_hours in _BANDS:
        bands.append(
            {
                "band": name,
                "min_hours": min_hours,
                "max_hours": max_hours,
                "count": band_counts[name],
            }
        )

    return {
        "days": days,
        "source": source,
        "total": len(rows),
        "never_assessed": band_counts["never_assessed"],
        "bands": bands,
        "by_source": by_source,
    }


compute_assessment_lag = assessment_lag
get_assessment_lag = assessment_lag


def _self_test() -> None:
    from datetime import timedelta

    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()

    now = datetime.now(timezone.utc)
    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="lag-2h",
                last_assessed=now - timedelta(hours=2),
            ),
            McpServerRegistry(
                server_id="lag-100h",
                last_assessed=now - timedelta(hours=100),
            ),
            McpServerRegistry(
                server_id="lag-400h",
                last_assessed=now - timedelta(hours=400),
            ),
            McpServerRegistry(server_id="lag-never"),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    test_app = FastAPI()

    @test_app.get("/api/registry/assessment-lag")
    def test_endpoint(
        days: int = Query(30, ge=1, le=365),
        source: Optional[str] = Query(None),
        db: Session = Depends(get_session),
    ):
        return assessment_lag(db, days=days, source=source)

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/registry/assessment-lag")
    assert response.status_code == 200
    payload = response.json()
    assert sum(band["count"] for band in payload["bands"]) == 4
    assert payload["never_assessed"] == 1
    print("PASS")


if __name__ == "__main__":
    _self_test()
"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Delegates to the service's logic module,
injecting the real Session via Depends(get_session)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import List

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import indicator_age_buckets

router = APIRouter(prefix="/api", tags=["threat_intel_indicator_age_buckets"])


class IndicatorTypeStats(BaseModel):
    indicator_type: str
    total: int
    distinct_indicators: int
    fresh_7d: int
    stale_7d: int
    stale_30d: int
    aggregator_rows: int
    direct_rows: int


class Totals(BaseModel):
    indicators: int
    types: int


class IndicatorAgeBucketsResponse(BaseModel):
    days: int
    by_type: List[IndicatorTypeStats]
    totals: Totals


@router.get(
    "/threatintel/indicator-age",
    response_model=IndicatorAgeBucketsResponse,
    name="threat_intel_indicator_age_buckets",
)
def get_indicator_age_buckets(
    days: int = 30, db: Session = Depends(get_session)
) -> IndicatorAgeBucketsResponse:
    """Return freshness buckets for threat‑intel indicators."""
    result = indicator_age_buckets(db, days)
    return IndicatorAgeBucketsResponse(**result)


# --------------------------------------------------------------------------- #
# __main__ self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # Build an in‑memory SQLite engine compatible with the app's models.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Create tables for all app models.
    from app.models import Base  # noqa: F401

    Base.metadata.create_all(engine)

    # Seed test data.
    test_session: Session = SessionLocal()
    now = datetime.utcnow()
    rows = [
        ThreatIntelRef(
            indicator_type="type_a",
            indicator_value="val_a1",
            source="src_a",
            source_url="https://example.com/a1",
            pulse_id="pulse_a1",
            pulse_created=now,
            fetched_at=now - timedelta(days=1),
            is_aggregator=False,
        ),
        ThreatIntelRef(
            indicator_type="type_a",
            indicator_value="val_a2",
            source="src_a",
            source_url="https://example.com/a2",
            pulse_id="pulse_a2",
            pulse_created=now,
            fetched_at=now - timedelta(days=10),
            is_aggregator=True,
        ),
        ThreatIntelRef(
            indicator_type="type_b",
            indicator_value="val_b1",
            source="src_b",
            source_url="https://example.com/b1",
            pulse_id="pulse_b1",
            pulse_created=now,
            fetched_at=now - timedelta(days=40),
            is_aggregator=False,
        ),
        ThreatIntelRef(
            indicator_type="type_b",
            indicator_value="val_b2",
            source="src_b",
            source_url="https://example.com/b2",
            pulse_id="pulse_b2",
            pulse_created=now,
            fetched_at=now - timedelta(days=2),
            is_aggregator=False,
        ),
    ]
    test_session.add_all(rows)
    test_session.commit()

    # Build FastAPI app and override the session dependency.
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(router)

    def get_test_session() -> Session:  # type: ignore
        return test_session

    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    # Perform request.
    response = client.get("/api/threatintel/indicator-age?days=30")
    assert response.status_code == 200, f"Unexpected status {response.status_code}"
    payload = response.json()

    # Assertions per contract.
    assert len(payload["by_type"]) == 2, "Expected 2 indicator types"
    assert payload["totals"]["indicators"] == 4, "Expected 4 total indicators"
    assert payload["totals"]["types"] == 2, "Expected 2 distinct types"

    # Find the type that has the 1‑day fresh row.
    type_a_stats = next(
        (t for t in payload["by_type"] if t["indicator_type"] == "type_a"), None
    )
    assert type_a_stats is not None, "type_a missing"
    assert type_a_stats["fresh_7d"] >= 1, "fresh_7d bucket for type_a should be >= 1"

    print("PASS")
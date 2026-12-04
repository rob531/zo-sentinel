"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Generator

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import ThreatIntelRef

from .logic import indicator_age_rollup

router = APIRouter(prefix="/api/threat-intel", tags=["threat-intel"])


class Bucket(BaseModel):
    age_bucket: str
    indicator_type: str
    count: int


class Totals(BaseModel):
    total_refs: int
    stale_refs: int
    aggregator_refs: int
    distinct_pulses: int


class IndicatorAgeResponse(BaseModel):
    generated_at: datetime
    buckets: list[Bucket]
    totals: Totals


@router.get("/indicator-age", response_model=IndicatorAgeResponse)
def get_indicator_age(db: Session = Depends(get_session)) -> IndicatorAgeResponse:
    data = indicator_age_rollup(db)
    return IndicatorAgeResponse(**data)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from datetime import timedelta

    # ------------------------------------------------------------------- #
    # Test DB setup (in‑memory SQLite)
    # ------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    Base.metadata.create_all(bind=engine)

    # ------------------------------------------------------------------- #
    # Dependency override
    # ------------------------------------------------------------------- #
    def get_test_session() -> Generator[Session, None, None]:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------- #
    # Seed test data
    # ------------------------------------------------------------------- #
    now = datetime.utcnow()
    refs = [
        ThreatIntelRef(
            id=1,
            indicator_type="ip",
            indicator_value="1.1.1.1",
            pulse_id="p1",
            pulse_name="Pulse One",
            pulse_created=now - timedelta(days=10),
            is_aggregator=False,
            source="sourceA",
            source_url="http://example.com/a",
            fetched_at=now - timedelta(days=0),
        ),
        ThreatIntelRef(
            id=2,
            indicator_type="domain",
            indicator_value="example.com",
            pulse_id="p2",
            pulse_name="Pulse Two",
            pulse_created=now - timedelta(days=20),
            is_aggregator=False,
            source="sourceB",
            source_url="http://example.com/b",
            fetched_at=now - timedelta(days=3),
        ),
        ThreatIntelRef(
            id=3,
            indicator_type="ip",
            indicator_value="2.2.2.2",
            pulse_id="p1",
            pulse_name="Pulse One",
            pulse_created=now - timedelta(days=15),
            is_aggregator=True,
            source="sourceA",
            source_url="http://example.com/a",
            fetched_at=now - timedelta(days=40),
        ),
        ThreatIntelRef(
            id=4,
            indicator_type="hash",
            indicator_value="deadbeef",
            pulse_id="p3",
            pulse_name="Pulse Three",
            pulse_created=now - timedelta(days=5),
            is_aggregator=False,
            source="sourceC",
            source_url="http://example.com/c",
            fetched_at=now - timedelta(days=90),
        ),
        ThreatIntelRef(
            id=5,
            indicator_type="ip",
            indicator_value="3.3.3.3",
            pulse_id="p4",
            pulse_name="Pulse Four",
            pulse_created=now - timedelta(days=2),
            is_aggregator=False,
            source="sourceD",
            source_url="http://example.com/d",
            fetched_at=now - timedelta(days=200),
        ),
    ]

    with SessionLocal() as db:
        db.add_all(refs)
        db.commit()

    # ------------------------------------------------------------------- #
    # FastAPI app for testing
    # ------------------------------------------------------------------- #
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)
    resp = client.get("/api/threat-intel/indicator-age")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    payload = resp.json()

    # ------------------------------------------------------------------- #
    # Assertions per acceptance criteria
    # ------------------------------------------------------------------- #
    assert payload["totals"]["total_refs"] == 5, "total_refs mismatch"
    assert payload["totals"]["stale_refs"] >= 1, "stale_refs too low"
    assert payload["totals"]["aggregator_refs"] >= 1, "aggregator_refs too low"

    bucket_sum = sum(b["count"] for b in payload["buckets"])
    assert bucket_sum == 5, f"bucket counts sum {bucket_sum} != 5"

    print("PASS")
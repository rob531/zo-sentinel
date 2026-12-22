"""logic.py -- data/computation layer for threat_intel_pulse_size_histogram service.

Provides a pure function that operates over a SQLAlchemy Session and a
FastAPI endpoint for the contract. Mirrors the exemplar style.
"""

from __future__ import annotations

from datetime import datetime
from typing import Generator, List

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session, Base, engine as app_engine  # real DB layer
from app.models import ThreatIntelRef


# --------------------------------------------------------------------------- #
# Core computation
# --------------------------------------------------------------------------- #
def pulse_size_histogram(db: Session) -> dict:
    """Return histogram data for threat intel pulse sizes.

    The result shape matches the contract:
    {
        "total_refs": int,
        "distinct_pulses": int,
        "buckets": [
            {"bucket": str, "pulse_count": int, "ref_count": int},
            ...
        ],
        "top_pulses": [
            {
                "pulse_id": int,
                "pulse_name": str | None,
                "ref_count": int,
                "is_aggregator": bool,
                "pulse_created": str | None,
            },
            ...
        ],
    }
    """
    # aggregate per pulse
    pulse_agg = (
        select(
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.pulse_created,
            func.count().label("ref_count"),
        )
        .group_by(
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.pulse_created,
        )
        .subquery()
    )

    rows = db.execute(select(pulse_agg)).all()

    total_refs = sum(r.ref_count for r in rows)
    distinct_pulses = len(rows)

    # bucket aggregation
    bucket_defs = [
        ("1", lambda c: c == 1),
        ("2-5", lambda c: 2 <= c <= 5),
        ("6-20", lambda c: 6 <= c <= 20),
        ("21+", lambda c: c >= 21),
    ]
    bucket_map = {label: {"bucket": label, "pulse_count": 0, "ref_count": 0} for label, _ in bucket_defs}

    for r in rows:
        cnt = r.ref_count
        for label, pred in bucket_defs:
            if pred(cnt):
                bucket_map[label]["pulse_count"] += 1
                bucket_map[label]["ref_count"] += cnt
                break

    buckets = list(bucket_map.values())

    # top pulses (max 20)
    top_rows = sorted(rows, key=lambda r: r.ref_count, reverse=True)[:20]
    top_pulses = [
        {
            "pulse_id": r.pulse_id,
            "pulse_name": r.pulse_name,
            "ref_count": r.ref_count,
            "is_aggregator": r.is_aggregator,
            "pulse_created": r.pulse_created.isoformat() if r.pulse_created else None,
        }
        for r in top_rows
    ]

    return {
        "total_refs": total_refs,
        "distinct_pulses": distinct_pulses,
        "buckets": buckets,
        "top_pulses": top_pulses,
    }


# --------------------------------------------------------------------------- #
# FastAPI wiring
# --------------------------------------------------------------------------- #
class BucketOut(BaseModel):
    bucket: str
    pulse_count: int
    ref_count: int


class TopPulseOut(BaseModel):
    pulse_id: int
    pulse_name: str | None
    ref_count: int
    is_aggregator: bool
    pulse_created: str | None


class HistogramResponse(BaseModel):
    total_refs: int
    distinct_pulses: int
    buckets: List[BucketOut]
    top_pulses: List[TopPulseOut]


def create_app() -> FastAPI:
    app = FastAPI()

    @app.get(
        "/api/threat-intel/pulse-size-histogram",
        response_model=HistogramResponse,
        tags=["threat-intel"],
    )
    def get_histogram(db: Session = Depends(get_session)):
        return pulse_size_histogram(db)

    return app


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # in‑memory SQLite engine mirroring the real models
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    # dependency override
    def get_test_session() -> Generator[Session, None, None]:
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    # seed data: three pulses with 1, 3, 25 refs
    def seed():
        db = TestSession()
        now = datetime.utcnow()
        # pulse 1 – 1 ref
        db.add(
            ThreatIntelRef(
                indicator_type="type",
                indicator_value="val1",
                pulse_id=1,
                pulse_name="Pulse One",
                source="src",
                source_url="http://example.com/1",
                is_aggregator=False,
                pulse_created=now,
                fetched_at=now,
            )
        )
        # pulse 2 – 3 refs
        for i in range(3):
            db.add(
                ThreatIntelRef(
                    indicator_type="type",
                    indicator_value=f"val2-{i}",
                    pulse_id=2,
                    pulse_name="Pulse Two",
                    source="src",
                    source_url="http://example.com/2",
                    is_aggregator=False,
                    pulse_created=now,
                    fetched_at=now,
                )
            )
        # pulse 3 – 25 refs
        for i in range(25):
            db.add(
                ThreatIntelRef(
                    indicator_type="type",
                    indicator_value=f"val3-{i}",
                    pulse_id=3,
                    pulse_name="Pulse Three",
                    source="src",
                    source_url="http://example.com/3",
                    is_aggregator=True,
                    pulse_created=now,
                    fetched_at=now,
                )
            )
        db.commit()
        db.close()

    seed()

    app = create_app()
    app.dependency_overrides[get_session] = get_test_session
    client = TestClient(app)

    resp = client.get("/api/threat-intel/pulse-size-histogram")
    assert resp.status_code == 200, f"status {resp.status_code}"
    data = resp.json()

    assert data["distinct_pulses"] == 3, "distinct_pulses mismatch"
    assert data["total_refs"] == 29, "total_refs mismatch"
    assert data["top_pulses"][0]["ref_count"] == 25, "top pulse count mismatch"
    bucket_pulse_sum = sum(b["pulse_count"] for b in data["buckets"])
    assert bucket_pulse_sum == data["distinct_pulses"], "bucket sum mismatch"

    print("PASS")
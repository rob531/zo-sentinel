"""services/staged/threat_intel_indicator_age_rollup/logic.py

Data/computation layer for the “threat‑intel‑indicator‑age‑rollup” service.
All queries are performed against the real `app.models` ORM classes via a
SQLAlchemy `Session`.  The module provides a single pure function that the
router can call; a tiny self‑test is included under `__main__`.
"""

from __future__ import annotations

import datetime as _dt
from collections import defaultdict
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ThreatIntelRef


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def indicator_age_rollup(db: Session) -> Dict:
    """
    Return a roll‑up of threat‑intel indicator ages.

    The result shape matches the contract expected by the router:

    {
        "generated_at": "<ISO‑8601 timestamp>",
        "buckets": [
            {"age_bucket": "0-1", "indicator_type": "ip", "count": 3},
            ...
        ],
        "totals": {
            "total_refs": 5,
            "stale_refs": 2,
            "aggregator_refs": 1,
            "distinct_pulses": 4
        }
    }

    Bucketing (age in days, computed as ``now - fetched_at``):
        0‑1, 2‑7, 8‑30, 31‑90, 90+

    * ``stale_refs`` – refs older than 30 days.
    * ``aggregator_refs`` – refs where ``is_aggregator`` is true.
    * ``distinct_pulses`` – count of distinct ``pulse_id`` values.
    """
    now = _dt.datetime.utcnow()

    # Pull the minimal columns we need; let the ORM materialise rows.
    rows = db.execute(
        select(
            ThreatIntelRef.id,
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.fetched_at,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.pulse_id,
        )
    ).all()

    # Helper to map a day count to a bucket label.
    def bucket_label(days: int) -> str:
        if days <= 1:
            return "0-1"
        if days <= 7:
            return "2-7"
        if days <= 30:
            return "8-30"
        if days <= 90:
            return "31-90"
        return "90+"

    # Aggregation structures.
    bucket_counts: Dict[tuple[str, str], int] = defaultdict(int)  # (bucket, indicator_type) -> count
    stale_refs = 0
    aggregator_refs = 0
    pulse_ids = set()

    for (
        _id,
        indicator_type,
        fetched_at,
        is_aggregator,
        pulse_id,
    ) in rows:
        # ``fetched_at`` is stored as a ``datetime`` (timezone‑aware or naive);
        # treat it as UTC for the purpose of age calculation.
        age_days = (now - fetched_at).days
        bucket = bucket_label(age_days)

        bucket_counts[(bucket, indicator_type)] += 1

        if age_days > 30:
            stale_refs += 1
        if is_aggregator:
            aggregator_refs += 1
        if pulse_id is not None:
            pulse_ids.add(pulse_id)

    # Build the bucket list in a deterministic order.
    buckets: List[Dict] = [
        {"age_bucket": bucket, "indicator_type": itype, "count": count}
        for (bucket, itype), count in sorted(bucket_counts.items())
    ]

    result: Dict = {
        "generated_at": now.replace(microsecond=0).isoformat() + "Z",
        "buckets": buckets,
        "totals": {
            "total_refs": len(rows),
            "stale_refs": stale_refs,
            "aggregator_refs": aggregator_refs,
            "distinct_pulses": len(pulse_ids),
        },
    }
    return result


# --------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Import the real session factory and Base metadata.
    from app.db import Base, get_session  # type: ignore

    # ------------------------------------------------------------------- #
    # Test DB setup – an in‑memory SQLite database.
    # ------------------------------------------------------------------- #
    TEST_ENGINE = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSessionLocal = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)

    Base.metadata.create_all(TEST_ENGINE)

    def get_test_session() -> Session:  # pragma: no cover
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------- #
    # FastAPI app with a single endpoint that uses the logic above.
    # ------------------------------------------------------------------- #
    app = FastAPI()

    @app.get("/api/threat-intel/indicator-age")
    def endpoint(db: Session = Depends(get_test_session)):
        return indicator_age_rollup(db)

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Seed test data.
    # ------------------------------------------------------------------- #
    now = _dt.datetime.utcnow()
    test_refs = [
        # Fresh (0‑1 day)
        ThreatIntelRef(
            id=1,
            indicator_type="ip",
            indicator_value="1.2.3.4",
            pulse_id="p1",
            pulse_name="Pulse One",
            pulse_created=now,
            is_aggregator=False,
            source="src",
            source_url="http://example.com",
            fetched_at=now - _dt.timedelta(hours=12),
        ),
        # 3 days old (2‑7)
        ThreatIntelRef(
            id=2,
            indicator_type="domain",
            indicator_value="example.com",
            pulse_id="p2",
            pulse_name="Pulse Two",
            pulse_created=now,
            is_aggregator=False,
            source="src",
            source_url="http://example.com",
            fetched_at=now - _dt.timedelta(days=3),
        ),
        # 15 days old (8‑30) – stale
        ThreatIntelRef(
            id=3,
            indicator_type="ip",
            indicator_value="5.6.7.8",
            pulse_id="p3",
            pulse_name="Pulse Three",
            pulse_created=now,
            is_aggregator=True,
            source="src",
            source_url="http://example.com",
            fetched_at=now - _dt.timedelta(days=15),
        ),
        # 45 days old (31‑90) – stale
        ThreatIntelRef(
            id=4,
            indicator_type="hash",
            indicator_value="deadbeef",
            pulse_id="p4",
            pulse_name="Pulse Four",
            pulse_created=now,
            is_aggregator=False,
            source="src",
            source_url="http://example.com",
            fetched_at=now - _dt.timedelta(days=45),
        ),
        # 120 days old (90+) – stale
        ThreatIntelRef(
            id=5,
            indicator_type="ip",
            indicator_value="9.10.11.12",
            pulse_id="p5",
            pulse_name="Pulse Five",
            pulse_created=now,
            is_aggregator=False,
            source="src",
            source_url="http://example.com",
            fetched_at=now - _dt.timedelta(days=120),
        ),
    ]

    # Insert rows.
    with TestSessionLocal() as db:
        db.add_all(test_refs)
        db.commit()

    # ------------------------------------------------------------------- #
    # Run the request and validate the contract.
    # ------------------------------------------------------------------- #
    resp = client.get("/api/threat-intel/indicator-age")
    assert resp.status_code == 200, f"unexpected status {resp.status_code}"
    payload = resp.json()

    # Basic sanity checks per the acceptance criteria.
    assert payload["totals"]["total_refs"] == 5
    assert payload["totals"]["stale_refs"] >= 1
    assert payload["totals"]["aggregator_refs"] >= 1
    bucket_sum = sum(b["count"] for b in payload["buckets"])
    assert bucket_sum == 5, f"bucket sum {bucket_sum} != 5"

    print("PASS")
    sys.exit(0)
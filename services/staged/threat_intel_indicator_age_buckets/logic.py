"""logic.py -- data/computation for the threat_intel_indicator_age_buckets service.

Provides a pure function that aggregates ThreatIntelRef rows by indicator_type and
age buckets of the `fetched_at` timestamp.  The router layer can call this
function with a SQLAlchemy Session (provided by FastAPI's Depends(get_session)).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import ThreatIntelRef
from app.db import Base, get_session  # noqa: F401  (exported for test overrides)


def indicator_age_buckets(db: Session, days: int) -> Dict:
    """
    Aggregate threat‑intel indicator rows by ``indicator_type`` and age buckets.

    Buckets (based on the age of ``fetched_at`` in days):
        * fresh_7d   – age ≤ 7
        * stale_7d   – 7 < age ≤ 30
        * stale_30d  – age > 30

    For each ``indicator_type`` the function returns:
        - total rows
        - distinct indicator values
        - counts per bucket
        - aggregator rows vs direct rows (``is_aggregator`` flag)

    The overall response shape matches the service contract:
    {
        "days": int,
        "by_type": [
            {
                "indicator_type": str,
                "total": int,
                "distinct_indicators": int,
                "fresh_7d": int,
                "stale_7d": int,
                "stale_30d": int,
                "aggregator_rows": int,
                "direct_rows": int,
            },
            ...
        ],
        "totals": {
            "indicators": int,
            "types": int,
        },
    }
    """
    # age in days as a floating point number
    age_days = func.extract(
        "epoch", func.now() - ThreatIntelRef.fetched_at
    ) / 86400.0

    fresh_case = case((age_days <= 7, 1), else_=0)
    stale_7_case = case(((age_days > 7) & (age_days <= 30), 1), else_=0)
    stale_30_case = case((age_days > 30, 1), else_=0)
    agg_case = case((ThreatIntelRef.is_aggregator.is_(True), 1), else_=0)
    direct_case = case((ThreatIntelRef.is_aggregator.is_(False), 1), else_=0)

    stmt = (
        select(
            ThreatIntelRef.indicator_type,
            func.count().label("total"),
            func.count(func.distinct(ThreatIntelRef.indicator_value)).label(
                "distinct_indicators"
            ),
            func.sum(fresh_case).label("fresh_7d"),
            func.sum(stale_7_case).label("stale_7d"),
            func.sum(stale_30_case).label("stale_30d"),
            func.sum(agg_case).label("aggregator_rows"),
            func.sum(direct_case).label("direct_rows"),
        )
        .group_by(ThreatIntelRef.indicator_type)
    )

    rows = db.execute(stmt).all()

    by_type: List[Dict] = []
    total_indicators = 0
    for (
        indicator_type,
        total,
        distinct_indicators,
        fresh_7d,
        stale_7d,
        stale_30d,
        aggregator_rows,
        direct_rows,
    ) in rows:
        by_type.append(
            {
                "indicator_type": indicator_type,
                "total": int(total),
                "distinct_indicators": int(distinct_indicators),
                "fresh_7d": int(fresh_7d),
                "stale_7d": int(stale_7d),
                "stale_30d": int(stale_30d),
                "aggregator_rows": int(aggregator_rows),
                "direct_rows": int(direct_rows),
            }
        )
        total_indicators += int(distinct_indicators)

    response = {
        "days": days,
        "by_type": by_type,
        "totals": {"indicators": total_indicators, "types": len(by_type)},
    }
    return response


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # In‑memory SQLite for the self‑test
    engine = create_engine("sqlite:///:memory:", future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Create tables
    Base.metadata.create_all(engine)

    # Seed data
    now = datetime.utcnow()
    test_rows = [
        # indicator_type "malware", fresh (1 day old)
        ThreatIntelRef(
            id=1,
            indicator_type="malware",
            indicator_value="hash1",
            source="srcA",
            is_aggregator=False,
            pulse_id="p1",
            source_url="http://example.com/a",
            fetched_at=now - timedelta(days=1),
        ),
        # indicator_type "malware", stale_7d (10 days old)
        ThreatIntelRef(
            id=2,
            indicator_type="malware",
            indicator_value="hash2",
            source="srcB",
            is_aggregator=True,
            pulse_id="p2",
            source_url="http://example.com/b",
            fetched_at=now - timedelta(days=10),
        ),
        # indicator_type "phishing", stale_30d (40 days old)
        ThreatIntelRef(
            id=3,
            indicator_type="phishing",
            indicator_value="url1",
            source="srcC",
            is_aggregator=False,
            pulse_id="p3",
            source_url="http://example.com/c",
            fetched_at=now - timedelta(days=40),
        ),
        # indicator_type "phishing", fresh (2 days old)
        ThreatIntelRef(
            id=4,
            indicator_type="phishing",
            indicator_value="url2",
            source="srcD",
            is_aggregator=True,
            pulse_id="p4",
            source_url="http://example.com/d",
            fetched_at=now - timedelta(days=2),
        ),
    ]

    with SessionLocal() as db:
        db.add_all(test_rows)
        db.commit()

        result = indicator_age_buckets(db, days=30)

    # Assertions per contract
    assert isinstance(result, dict)
    assert "by_type" in result and isinstance(result["by_type"], list)
    assert len(result["by_type"]) == 2, "expected 2 indicator types"
    assert result["totals"]["indicators"] == 4, "expected 4 distinct indicators"
    assert result["totals"]["types"] == 2, "expected 2 types"

    # Find the entry for the type that has the 1‑day row ("malware")
    malware_entry = next(
        (e for e in result["by_type"] if e["indicator_type"] == "malware"), None
    )
    assert malware_entry is not None, "malware entry missing"
    assert malware_entry["fresh_7d"] >= 1, "fresh bucket should have at least one row"

    print("PASS")
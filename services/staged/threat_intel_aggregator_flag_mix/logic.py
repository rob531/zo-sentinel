"""logic.py -- data/computation layer for threat_intel_aggregator_flag_mix service.

Provides a single pure function that queries the real ThreatIntelRef table
using the real SQLAlchemy ORM models. The function returns a dict matching the
service contract.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ThreatIntelRef


def aggregator_flag_mix_histogram(db: Session) -> Dict:
    """
    Return counts of ThreatIntelRef rows grouped by ``is_aggregator`` and a
    breakdown by ``source`` within each bucket.

    Shape::
        {
            "aggregator": {
                "true": {
                    "count": int,
                    "by_source": [{"source": str, "count": int}, ...]
                },
                "false": {
                    "count": int,
                    "by_source": [{"source": str, "count": int}, ...]
                }
            },
            "total": int,
            "computed_at": "<ISO8601 UTC timestamp>"
        }
    """
    # total rows
    total = db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar_one()

    # counts per aggregator flag
    agg_counts = dict(
        db.execute(
            select(ThreatIntelRef.is_aggregator, func.count())
            .group_by(ThreatIntelRef.is_aggregator)
        ).all()
    )

    # counts per aggregator flag + source
    source_rows = db.execute(
        select(
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.source,
            func.count(),
        )
        .group_by(ThreatIntelRef.is_aggregator, ThreatIntelRef.source)
    ).all()

    # build by_source structures
    by_source: Dict[bool, List[Dict[str, int]]] = {True: [], False: []}
    for is_agg, src, cnt in source_rows:
        by_source[bool(is_agg)].append({"source": src, "count": int(cnt)})

    # assemble final dict
    result = {
        "aggregator": {
            "true": {
                "count": int(agg_counts.get(True, 0)),
                "by_source": by_source[True],
            },
            "false": {
                "count": int(agg_counts.get(False, 0)),
                "by_source": by_source[False],
            },
        },
        "total": int(total),
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }
    return result


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the Base metadata to create tables in the in‑memory DB
    from app.db import Base

    # In‑memory SQLite engine
    engine = create_engine(
        "sqlite:///:memory:",
        echo=False,
        future=True,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, future=True)

    # Seed data
    with SessionLocal() as sess:
        now = datetime.utcnow()
        rows = [
            ThreatIntelRef(
                id=1,
                indicator_type="type1",
                indicator_value="value1",
                pulse_id="p1",
                source="srcA",
                source_url="http://example.com/a",
                is_aggregator=True,
                fetched_at=now,
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="type2",
                indicator_value="value2",
                pulse_id="p2",
                source="srcB",
                source_url="http://example.com/b",
                is_aggregator=True,
                fetched_at=now,
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="type3",
                indicator_value="value3",
                pulse_id="p3",
                source="srcA",
                source_url="http://example.com/a",
                is_aggregator=False,
                fetched_at=now,
            ),
            ThreatIntelRef(
                id=4,
                indicator_type="type4",
                indicator_value="value4",
                pulse_id="p4",
                source="srcA",
                source_url="http://example.com/a",
                is_aggregator=False,
                fetched_at=now,
            ),
        ]
        sess.add_all(rows)
        sess.commit()

        # Run the function under test
        out = aggregator_flag_mix_histogram(sess)

    # Assertions per acceptance criteria
    assert out["total"] == 4, "total count mismatch"
    assert out["aggregator"]["true"]["count"] == 2, "true aggregator count mismatch"
    assert out["aggregator"]["false"]["count"] == 2, "false aggregator count mismatch"

    # Build lookup for by_source counts
    def src_counts(bucket):
        return {entry["source"]: entry["count"] for entry in bucket["by_source"]}

    true_src = src_counts(out["aggregator"]["true"])
    false_src = src_counts(out["aggregator"]["false"])

    assert true_src == {"srcA": 1, "srcB": 1}, "true by_source mismatch"
    assert false_src == {"srcA": 2}, "false by_source mismatch"

    print("PASS")
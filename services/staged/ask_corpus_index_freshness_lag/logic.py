"""logic.py – data/computation for ask_corpus_index_freshness_lag service.

Provides a pure function that inspects the real AskCorpusDoc table and
returns freshness statistics. The function is deliberately side‑effect free
and can be exercised directly in tests.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AskCorpusDoc


def freshness_stats(db: Session) -> Dict:
    """Return index freshness metrics.

    The newest ``indexed_at`` timestamp is treated as the reference “now”.
    Rows are bucketed by the number of days between that reference and their
    own ``indexed_at`` value.

    Returns
    -------
    dict
        {
            "total_rows": int,
            "distinct_servers": int,
            "buckets": [{"bucket": str, "count": int}, ...],
            "oldest_indexed_at": datetime,
            "newest_indexed_at": datetime,
            "stale_over_30d": int,
        }
    """
    # aggregate totals
    total_rows = db.execute(select(func.count()).select_from(AskCorpusDoc)).scalar_one()
    distinct_servers = db.execute(
        select(func.count(func.distinct(AskCorpusDoc.server_id)))
    ).scalar_one()
    oldest_indexed_at = db.execute(select(func.min(AskCorpusDoc.indexed_at))).scalar_one()
    newest_indexed_at = db.execute(select(func.max(AskCorpusDoc.indexed_at))).scalar_one()

    # fetch all indexed_at values for bucket calculation
    indexed_ats: List[datetime] = [
        row[0] for row in db.execute(select(AskCorpusDoc.indexed_at)).all()
    ]

    # initialise bucket counters
    bucket_counts = {
        "0-1": 0,
        "2-7": 0,
        "8-30": 0,
        "31-90": 0,
        "90+": 0,
    }
    stale_over_30d = 0

    for ts in indexed_ats:
        days_diff = (newest_indexed_at - ts).days
        if days_diff <= 1:
            bucket_counts["0-1"] += 1
        elif days_diff <= 7:
            bucket_counts["2-7"] += 1
        elif days_diff <= 30:
            bucket_counts["8-30"] += 1
        elif days_diff <= 90:
            bucket_counts["31-90"] += 1
        else:
            bucket_counts["90+"] += 1

        if days_diff > 30:
            stale_over_30d += 1

    buckets = [{"bucket": k, "count": v} for k, v in bucket_counts.items()]

    return {
        "total_rows": total_rows,
        "distinct_servers": distinct_servers,
        "buckets": buckets,
        "oldest_indexed_at": oldest_indexed_at,
        "newest_indexed_at": newest_indexed_at,
        "stale_over_30d": stale_over_30d,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base, get_session  # real app DB utilities

    # ------------------------------------------------------------------- #
    # Build an in‑memory SQLite DB that mirrors the real schema
    # ------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Dependency override for the test FastAPI app
    def override_get_session() -> Session:
        with SessionLocal() as sess:
            yield sess

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    # ------------------------------------------------------------------- #
    # Seed deterministic data
    # ------------------------------------------------------------------- #
    reference = datetime(2023, 1, 1, 12, 0, 0)  # fixed “now” for the test
    offsets = [0, 3, 10, 45, 200]  # days ago from reference (newest is 0)

    with SessionLocal() as sess:
        for i, off in enumerate(offsets, start=1):
            doc = AskCorpusDoc(
                server_id=f"server_{i}",
                snippet="test snippet",
                terms="[]",
                content_hash=f"hash_{i}",
                indexed_at=reference - timedelta(days=off),
            )
            sess.add(doc)
        sess.commit()

    # ------------------------------------------------------------------- #
    # Execute the logic and validate expectations
    # ------------------------------------------------------------------- #
    with SessionLocal() as sess:
        stats = freshness_stats(sess)

    assert stats["total_rows"] == 5, "total rows mismatch"
    # bucket "0-1" should contain the row with offset 0
    bucket_0_1 = next(b for b in stats["buckets"] if b["bucket"] == "0-1")
    assert bucket_0_1["count"] == 1, "0‑1 day bucket count mismatch"
    # stale_over_30d should count offsets 45 and 200
    assert stats["stale_over_30d"] == 2, "stale over 30d count mismatch"

    print("PASS")
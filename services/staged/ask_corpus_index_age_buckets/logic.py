"""logic.py -- corpus index age and freshness computations."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.models import AskCorpusDoc


_BUCKET_ORDER = (
    "lt_1d",
    "1_7d",
    "7_30d",
    "gt_30d",
    "null_indexed_at",
)


def get_index_age_buckets(db: Session) -> Dict[str, object]:
    """Return the corpus size, freshness distribution, and content metadata."""
    now = datetime.utcnow()
    cutoff_1d = now - timedelta(days=1)
    cutoff_7d = now - timedelta(days=7)
    cutoff_30d = now - timedelta(days=30)

    bucket_expression = case(
        (AskCorpusDoc.indexed_at.is_(None), "null_indexed_at"),
        (AskCorpusDoc.indexed_at >= cutoff_30d, "gt_30d"),
        (AskCorpusDoc.indexed_at >= cutoff_7d, "7_30d"),
        (AskCorpusDoc.indexed_at >= cutoff_1d, "1_7d"),
        else_="lt_1d",
    )

    bucket_rows = db.execute(
        select(bucket_expression.label("bucket"), func.count().label("count"))
        .select_from(AskCorpusDoc)
        .group_by(bucket_expression)
    ).all()

    bucket_counts = {bucket: 0 for bucket in _BUCKET_ORDER}
    for bucket, count in bucket_rows:
        bucket_counts[str(bucket)] = int(count)

    metrics = db.execute(
        select(
            func.count().label("total_docs"),
            func.count(func.distinct(AskCorpusDoc.server_id)).label(
                "distinct_servers"
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            or_(
                                AskCorpusDoc.content_hash.is_(None),
                                AskCorpusDoc.content_hash == "",
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("missing_content_hash"),
            func.coalesce(
                func.avg(func.length(AskCorpusDoc.snippet)),
                0.0,
            ).label("avg_snippet_chars"),
        ).select_from(AskCorpusDoc)
    ).one()

    buckets: List[Dict[str, object]] = [
        {"bucket": bucket, "count": bucket_counts[bucket]}
        for bucket in _BUCKET_ORDER
    ]

    return {
        "total_docs": int(metrics.total_docs),
        "distinct_servers": int(metrics.distinct_servers),
        "missing_content_hash": int(metrics.missing_content_hash),
        "avg_snippet_chars": float(metrics.avg_snippet_chars),
        "buckets": buckets,
    }


compute_index_age_buckets = get_index_age_buckets
index_age_buckets = get_index_age_buckets
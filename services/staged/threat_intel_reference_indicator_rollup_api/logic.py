"""Logic for the threat-intelligence reference indicator rollup API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def get_indicator_rollup(
    db: Session,
    days: int = 30,
    source: str | None = None,
) -> dict[str, Any]:
    """Summarise the filtered threat-intelligence reference inventory."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    filters = [ThreatIntelRef.fetched_at >= cutoff]
    if source is not None:
        filters.append(ThreatIntelRef.source == source)

    total = int(
        db.execute(
            select(func.count(ThreatIntelRef.id)).where(*filters)
        ).scalar_one()
    )

    indicator_rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            func.count(ThreatIntelRef.id),
            func.count(func.distinct(ThreatIntelRef.indicator_value)),
            func.sum(
                case(
                    (ThreatIntelRef.is_aggregator.is_(True), 1),
                    else_=0,
                )
            ),
            func.max(ThreatIntelRef.fetched_at),
        )
        .where(*filters)
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(
            func.count(ThreatIntelRef.id).desc(),
            ThreatIntelRef.indicator_type.asc(),
        )
    ).all()

    by_indicator_type = []
    for indicator_type, count, distinct_values, aggregator_count, newest_fetched_at in indicator_rows:
        if newest_fetched_at is None:
            newest = None
        elif isinstance(newest_fetched_at, datetime):
            newest = newest_fetched_at.isoformat()
        else:
            newest = str(newest_fetched_at)
        by_indicator_type.append(
            {
                "indicator_type": str(indicator_type),
                "count": int(count),
                "distinct_values": int(distinct_values),
                "aggregator_count": int(aggregator_count or 0),
                "newest_fetched_at": newest,
            }
        )

    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(ThreatIntelRef.id),
            func.count(func.distinct(ThreatIntelRef.indicator_type)),
        )
        .where(*filters)
        .group_by(ThreatIntelRef.source)
        .order_by(
            func.count(ThreatIntelRef.id).desc(),
            ThreatIntelRef.source.asc(),
        )
    ).all()

    by_source = [
        {
            "source": str(source_name),
            "count": int(count),
            "indicator_types": int(indicator_types),
        }
        for source_name, count, indicator_types in source_rows
    ]

    return {
        "days": int(days),
        "total": total,
        "by_indicator_type": by_indicator_type,
        "by_source": by_source,
    }


indicator_rollup = get_indicator_rollup
compute_indicator_rollup = get_indicator_rollup


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as LocalSession

    engine = create_engine("sqlite:///:memory:")
    ThreatIntelRef.__table__.create(engine)
    now = datetime.now(timezone.utc)

    with LocalSession(engine) as session:
        session.add_all(
            [
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.com",
                    pulse_id="pulse-1",
                    pulse_name="Example pulse",
                    pulse_created=now,
                    is_aggregator=False,
                    source="feed-a",
                    source_url="https://feed-a.example/refs/1",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.org",
                    pulse_id="pulse-1",
                    pulse_name="Example pulse",
                    pulse_created=now,
                    is_aggregator=True,
                    source="feed-a",
                    source_url="https://feed-a.example/refs/2",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    indicator_type="hash",
                    indicator_value="abc123",
                    pulse_id="pulse-2",
                    pulse_name="Other pulse",
                    pulse_created=now,
                    is_aggregator=False,
                    source="feed-b",
                    source_url="https://feed-b.example/refs/1",
                    fetched_at=now,
                ),
            ]
        )
        session.commit()
        result = get_indicator_rollup(session)

        assert result["total"] == 3
        assert any(
            entry["indicator_type"] == "domain" and entry["count"] == 2
            for entry in result["by_indicator_type"]
        )
        assert result["by_source"]

    print("PASS")
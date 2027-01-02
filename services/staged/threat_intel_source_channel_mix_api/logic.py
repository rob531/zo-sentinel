"""Threat intelligence source/channel distribution over the real data layer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def source_channel_mix(
    db: Session,
    indicator_type: Optional[str] = None,
    hours: Optional[int] = 168,
) -> Dict[str, Any]:
    """Return source/channel counts grouped by source and indicator type."""
    generated_at = datetime.now(timezone.utc)
    filters = []

    if indicator_type and indicator_type.strip().lower() != "all":
        filters.append(ThreatIntelRef.indicator_type == indicator_type)

    if hours is not None:
        cutoff = generated_at - timedelta(hours=hours)
        filters.append(ThreatIntelRef.fetched_at >= cutoff)

    statement = (
        select(
            ThreatIntelRef.source,
            ThreatIntelRef.indicator_type,
            func.count(ThreatIntelRef.id).label("rows"),
            func.count(distinct(ThreatIntelRef.indicator_value)).label(
                "distinct_indicators"
            ),
            func.count(distinct(ThreatIntelRef.pulse_id)).label("distinct_pulses"),
            func.sum(
                case(
                    (ThreatIntelRef.is_aggregator.is_(True), 1),
                    else_=0,
                )
            ).label("aggregator_rows"),
            func.max(ThreatIntelRef.fetched_at).label("last_fetched_at"),
        )
        .group_by(ThreatIntelRef.source, ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.source, ThreatIntelRef.indicator_type)
    )

    if filters:
        statement = statement.where(*filters)

    group_rows = db.execute(statement).all()
    sources: list[Dict[str, Any]] = []
    total_rows = 0
    source_names = set()
    indicator_types = set()

    for source, group_indicator_type, rows, indicators, pulses, aggregators, last_fetched in group_rows:
        source_name = str(source)
        indicator_type_name = str(group_indicator_type)
        sources.append(
            {
                "source": source_name,
                "indicator_type": indicator_type_name,
                "rows": int(rows or 0),
                "distinct_indicators": int(indicators or 0),
                "distinct_pulses": int(pulses or 0),
                "aggregator_rows": int(aggregators or 0),
                "last_fetched_at": (
                    last_fetched.isoformat() if isinstance(last_fetched, datetime) else None
                ),
            }
        )
        total_rows += int(rows or 0)
        source_names.add(source_name)
        indicator_types.add(indicator_type_name)

    return {
        "sources": sources,
        "totals": {
            "rows": total_rows,
            "sources": len(source_names),
            "indicator_types": len(indicator_types),
        },
        "generated_at": generated_at.isoformat(),
    }


get_source_channel_mix = source_channel_mix
build_source_channel_mix = source_channel_mix


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine("sqlite+pysqlite:///:memory:")
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        now = datetime.now(timezone.utc)
        test_db.add_all(
            [
                ThreatIntelRef(
                    id=1,
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-1",
                    pulse_name="Pulse 1",
                    is_aggregator=False,
                    source="source-a",
                    source_url="https://source-a.example/1",
                    fetched_at=now - timedelta(hours=1),
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-2",
                    pulse_name="Pulse 2",
                    is_aggregator=False,
                    source="source-a",
                    source_url="https://source-a.example/2",
                    fetched_at=now - timedelta(hours=2),
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="domain",
                    indicator_value="example.com",
                    pulse_id="pulse-3",
                    pulse_name="Pulse 3",
                    is_aggregator=False,
                    source="source-b",
                    source_url="https://source-b.example/1",
                    fetched_at=now - timedelta(hours=3),
                ),
                ThreatIntelRef(
                    id=4,
                    indicator_type="domain",
                    indicator_value="example.net",
                    pulse_id="pulse-4",
                    pulse_name="Pulse 4",
                    is_aggregator=True,
                    source="source-b",
                    source_url="https://source-b.example/2",
                    fetched_at=now - timedelta(hours=4),
                ),
            ]
        )
        test_db.commit()

        result = source_channel_mix(test_db)

        assert len(result["sources"]) == 2
        assert result["totals"]["sources"] == 2
        assert result["totals"]["indicator_types"] == 2
        assert result["totals"]["rows"] == 4
        assert sum(row["aggregator_rows"] for row in result["sources"]) == 1
        assert result["sources"][0]["distinct_indicators"] == 1
        assert result["sources"][0]["distinct_pulses"] == 2
        assert result["sources"][1]["distinct_indicators"] == 2
        assert result["sources"][1]["distinct_pulses"] == 2

    print("PASS")
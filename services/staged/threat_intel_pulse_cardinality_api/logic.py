"""Logic for threat-intel pulse cardinality metrics."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _row_value(row: Any, name: str, index: int) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    if hasattr(row, name):
        return getattr(row, name)
    if isinstance(row, Sequence) and not isinstance(row, (str, bytes)) and len(row) > index:
        return row[index]
    return None


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _timestamp_key(value: datetime) -> float:
    if value.tzinfo is None:
        return float(calendar.timegm(value.timetuple())) + value.microsecond / 1_000_000
    return value.timestamp()


def _is_aggregator(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "t", "yes", "y"}
    return bool(value)


def pulse_cardinality(rows: Iterable[Any]) -> Dict[str, Any]:
    """Compute pulse-feed cardinality and age metrics for threat-intel rows.

    Rows may be ORM instances, mappings, or positional row tuples. Rows with a
    NULL ``pulse_created`` participate in reference counts but not age math.
    """
    materialized: List[Any] = list(rows)
    pulse_ids = set()
    pulse_names = set()
    sources = set()
    indicator_types = set()
    dated_pulses: List[Tuple[float, datetime]] = []
    aggregator_refs = 0

    for row in materialized:
        pulse_id = _row_value(row, "pulse_id", 3)
        pulse_name = _row_value(row, "pulse_name", 4)
        source = _row_value(row, "source", 7)
        indicator_type = _row_value(row, "indicator_type", 1)

        if pulse_id is not None:
            pulse_ids.add(pulse_id)
        if pulse_name is not None:
            pulse_names.add(pulse_name)
        if source is not None:
            sources.add(source)
        if indicator_type is not None:
            indicator_types.add(indicator_type)

        if _is_aggregator(_row_value(row, "is_aggregator", 6)):
            aggregator_refs += 1

        created = _as_datetime(_row_value(row, "pulse_created", 5))
        if created is not None:
            dated_pulses.append((_timestamp_key(created), created))

    if dated_pulses:
        oldest = min(dated_pulses, key=lambda item: item[0])[1]
        newest = max(dated_pulses, key=lambda item: item[0])[1]
        newest_key = _timestamp_key(newest)
        ages = [
            (newest_key - timestamp) / 86400.0
            for timestamp, _ in dated_pulses
        ]
        median_age_days = float(median(ages))
        oldest_iso = oldest.isoformat()
        newest_iso = newest.isoformat()
    else:
        median_age_days = 0.0
        oldest_iso = ""
        newest_iso = ""

    total_refs = len(materialized)
    return {
        "pulse_ids": len(pulse_ids),
        "pulse_names": len(pulse_names),
        "sources": len(sources),
        "indicator_types": len(indicator_types),
        "total_refs": total_refs,
        "aggregator_refs": aggregator_refs,
        "direct_refs": total_refs - aggregator_refs,
        "oldest_pulse_created": oldest_iso,
        "newest_pulse_created": newest_iso,
        "median_age_days": median_age_days,
    }


def pulse_cardinality_from_db(db: Session) -> Dict[str, Any]:
    """Load threat-intel references from the real application database."""
    rows = db.execute(select(ThreatIntelRef)).scalars().all()
    return pulse_cardinality(rows)


if __name__ == "__main__":
    sample_rows = [
        ThreatIntelRef(
            id=1,
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Pulse One",
            pulse_created=datetime(2024, 1, 1),
            is_aggregator=True,
            source="feed-a",
            source_url="https://example.test/1",
            fetched_at=datetime(2024, 1, 2),
        ),
        ThreatIntelRef(
            id=2,
            indicator_type="domain",
            indicator_value="example.test",
            pulse_id="pulse-1",
            pulse_name="Pulse One",
            pulse_created=datetime(2024, 1, 1),
            is_aggregator=False,
            source="feed-b",
            source_url="https://example.test/2",
            fetched_at=datetime(2024, 1, 2),
        ),
        ThreatIntelRef(
            id=3,
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-2",
            pulse_name="Pulse Two",
            pulse_created=datetime(2024, 1, 2),
            is_aggregator=True,
            source="feed-a",
            source_url="https://example.test/3",
            fetched_at=datetime(2024, 1, 3),
        ),
        ThreatIntelRef(
            id=4,
            indicator_type="hash",
            indicator_value="a" * 64,
            pulse_id="pulse-2",
            pulse_name="Pulse Two",
            pulse_created=datetime(2024, 1, 2),
            is_aggregator=False,
            source="feed-c",
            source_url="https://example.test/4",
            fetched_at=datetime(2024, 1, 3),
        ),
        ThreatIntelRef(
            id=5,
            indicator_type="domain",
            indicator_value="two.example.test",
            pulse_id="pulse-3",
            pulse_name="Pulse Three",
            pulse_created=None,
            is_aggregator=False,
            source="feed-c",
            source_url="https://example.test/5",
            fetched_at=datetime(2024, 1, 4),
        ),
        ThreatIntelRef(
            id=6,
            indicator_type="ip",
            indicator_value="192.0.2.3",
            pulse_id="pulse-3",
            pulse_name="Pulse Three",
            pulse_created=datetime(2024, 1, 3),
            is_aggregator=False,
            source="feed-a",
            source_url="https://example.test/6",
            fetched_at=datetime(2024, 1, 4),
        ),
        ThreatIntelRef(
            id=7,
            indicator_type="url",
            indicator_value="https://example.test/7",
            pulse_id="pulse-3",
            pulse_name="Pulse Three",
            pulse_created=datetime(2024, 1, 3),
            is_aggregator=False,
            source="feed-b",
            source_url="https://example.test/7",
            fetched_at=datetime(2024, 1, 4),
        ),
    ]
    result = pulse_cardinality(sample_rows)
    assert result["total_refs"] == 7
    assert result["pulse_ids"] == 3
    assert result["aggregator_refs"] == 2
    assert isinstance(result["median_age_days"], float)
    assert result["median_age_days"] >= 0
    print("PASS")
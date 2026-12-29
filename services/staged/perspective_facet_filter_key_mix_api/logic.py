"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real Perspective records through the app SQLAlchemy session and
summarizes the facet-filter keys used by those perspectives.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Perspective


def _facet_filter_keys(facet_filters: Any) -> Iterable[str]:
    """Return the key names from a perspective's JSON facet filters."""
    if facet_filters is None:
        return ()

    if isinstance(facet_filters, str):
        try:
            facet_filters = json.loads(facet_filters)
        except (TypeError, ValueError):
            return ()

    if isinstance(facet_filters, Mapping):
        return tuple(str(key) for key in facet_filters.keys())

    return ()


def _build_facet_key_mix(
    facet_filters_values: Iterable[Any], limit: int
) -> Dict[str, Any]:
    """Build the facet-key mix response from decoded JSON values."""
    values = list(facet_filters_values)
    perspective_count = len(values)
    counts: Dict[str, int] = {}

    for facet_filters in values:
        for key in set(_facet_filter_keys(facet_filters)):
            counts[key] = counts.get(key, 0) + 1

    ordered_keys = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    if limit >= 0:
        ordered_keys = ordered_keys[:limit]

    keys: List[Dict[str, Any]] = [
        {
            "key": key,
            "perspective_count": count,
            "pct_of_perspectives": (
                float(count) * 100.0 / perspective_count
                if perspective_count
                else 0.0
            ),
        }
        for key, count in ordered_keys
    ]

    return {
        "keys": keys,
        "perspective_count": perspective_count,
        "distinct_key_count": len(counts),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def facet_key_mix(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Count facet-filter keys across all perspectives in the real database."""
    facet_filters_values = db.execute(
        select(Perspective.facet_filters)
    ).scalars().all()
    return _build_facet_key_mix(facet_filters_values, limit)


get_facet_key_mix = facet_key_mix


if __name__ == "__main__":
    result = _build_facet_key_mix(
        [
            {"source": "crm", "tier": "high"},
            {"source": "support"},
            {"tier": "low"},
        ],
        50,
    )
    assert result["perspective_count"] == 3
    assert result["distinct_key_count"] == 2
    assert result["keys"][0]["key"] == "source"
    assert result["keys"][0]["perspective_count"] == 2
    assert result["keys"][1]["key"] == "tier"
    assert result["keys"][1]["perspective_count"] == 2
    print("PASS")
"""logic.py -- the service's data/computation layer (one concern, one file).

Imports the real application data layer and computes facet-filter key usage
from the perspectives table without performing writes.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Perspective


FacetFilterRows = Iterable[Sequence[Any]]


def _json_object(value: Any) -> Any:
    """Return a JSON value, accepting a JSON-encoded string defensively."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return value


def _object_keys(value: Any) -> set[str]:
    """Collect object keys, including keys in nested JSON objects."""
    value = _json_object(value)
    keys: set[str] = set()

    if isinstance(value, Mapping):
        for key, nested in value.items():
            keys.add(str(key))
            keys.update(_object_keys(nested))
    elif isinstance(value, list):
        for item in value:
            keys.update(_object_keys(item))

    return keys


def _summarize_rows(rows: FacetFilterRows) -> dict[str, Any]:
    """Summarize persisted perspective rows into the API response shape."""
    counts: dict[str, int] = {}
    perspectives_scanned = 0

    for row in rows:
        perspectives_scanned += 1
        facet_filters = row[1] if len(row) > 1 else None
        for key in _object_keys(facet_filters):
            counts[key] = counts.get(key, 0) + 1

    return {
        "keys": [
            {"key": key, "perspectives": counts[key]}
            for key in sorted(counts)
        ],
        "perspectives_scanned": perspectives_scanned,
    }


def get_facet_filter_keys(db: Session) -> dict[str, Any]:
    """Return facet-filter key usage across all perspectives."""
    rows = db.execute(
        select(Perspective.id, Perspective.facet_filters)
    ).all()
    return _summarize_rows(rows)


def facet_filter_keys(db: Session) -> dict[str, Any]:
    """Compatibility alias for the service computation."""
    return get_facet_filter_keys(db)


if __name__ == "__main__":
    _test_rows = [
        (1, {"risk_tier": "high"}),
        (2, {"risk_tier": "low"}),
        (3, {"registry_source": "catalog"}),
    ]
    _test_result = _summarize_rows(_test_rows)
    assert _test_result["perspectives_scanned"] == 3
    assert {
        "key": "risk_tier",
        "perspectives": 2,
    } in _test_result["keys"]
    assert {
        "key": "registry_source",
        "perspectives": 1,
    } in _test_result["keys"]
    print("PASS")
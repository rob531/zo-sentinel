"""logic.py -- server registry metadata-key distribution computation."""

from __future__ import annotations

from typing import Dict, Iterable, Mapping, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


MetaDistribution = Dict[str, object]


def _distribution_from_rows(rows: Iterable[Tuple[object, object]]) -> MetaDistribution:
    server_count = 0
    servers_with_meta = 0
    key_counts: Dict[str, int] = {}

    for _server_id, meta in rows:
        server_count += 1
        if isinstance(meta, Mapping) and len(meta) > 0:
            servers_with_meta += 1
            for key in meta:
                key_name = str(key)
                key_counts[key_name] = key_counts.get(key_name, 0) + 1

    coverage_ratio = servers_with_meta / server_count if server_count else 0.0
    sorted_keys = sorted(key_counts.items(), key=lambda item: (-item[1], item[0]))[:25]

    return {
        "server_count": server_count,
        "servers_with_meta": servers_with_meta,
        "meta_coverage_ratio": coverage_ratio,
        "keys": [{"key": key, "count": count} for key, count in sorted_keys],
    }


def get_meta_key_distribution(db: Session) -> MetaDistribution:
    """Compute metadata-key counts over the real server registry."""
    rows = db.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.meta)
    ).all()
    return _distribution_from_rows(rows)


def meta_key_distribution(db: Session) -> MetaDistribution:
    """Compatibility alias for callers using the shorter service name."""
    return get_meta_key_distribution(db)


if __name__ == "__main__":
    result = _distribution_from_rows(
        [
            ("one", {"a": 1, "b": 2}),
            ("two", {"a": 3}),
            ("three", None),
        ]
    )
    assert result["server_count"] == 3
    assert result["servers_with_meta"] == 2
    assert abs(float(result["meta_coverage_ratio"]) - 0.67) < 0.01
    assert result["keys"] == [{"key": "a", "count": 2}, {"key": "b", "count": 1}]
    print("PASS")
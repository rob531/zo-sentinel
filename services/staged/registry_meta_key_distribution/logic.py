"""logic.py -- registry metadata key distribution service logic."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def _row_value(row: Any, name: str, index: int) -> Any:
    """Read a value from either an ORM object or a query tuple."""
    if hasattr(row, name):
        return getattr(row, name)
    if isinstance(row, Mapping):
        return row.get(name)
    return row[index]


def _as_mapping(value: Any) -> Dict[str, Any]:
    """Normalize a JSON metadata value to a mapping."""
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return dict(decoded) if isinstance(decoded, Mapping) else {}
    return {}


def compute_meta_key_distribution(rows: Iterable[Any]) -> Dict[str, Any]:
    """Compute metadata key counts and per-risk-tier counts."""
    materialized = list(rows)
    total_servers = len(materialized)
    tiers: List[str] = []
    key_counts: Dict[str, int] = {}
    key_tier_counts: Dict[str, Dict[str, int]] = {}

    for row in materialized:
        tier = _row_value(row, "risk_tier", 1) or "unknown"
        tier = str(tier)
        if tier not in tiers:
            tiers.append(tier)

        meta = _as_mapping(_row_value(row, "meta", 2))
        for key in meta:
            key_counts[key] = key_counts.get(key, 0) + 1
            key_tier_counts.setdefault(key, {})
            key_tier_counts[key][tier] = key_tier_counts[key].get(tier, 0) + 1

    keys: List[Dict[str, Any]] = []
    for key, count in key_counts.items():
        by_tier = {
            tier: int(key_tier_counts[key].get(tier, 0))
            for tier in tiers
        }
        keys.append(
            {
                "key": key,
                "count": int(count),
                "pct": float(count / total_servers * 100) if total_servers else 0.0,
                "by_tier": by_tier,
            }
        )

    keys.sort(key=lambda item: (-item["count"], item["key"]))
    total_key_occurrences = sum(key_counts.values())
    return {
        "total_servers": int(total_servers),
        "keys": keys,
        "keys_per_server_avg": (
            float(total_key_occurrences / total_servers) if total_servers else 0.0
        ),
    }


def query(conn: Session, days: int) -> Dict[str, Any]:
    """Read recent registry rows and compute their metadata key distribution."""
    days = int(days)
    cutoff = datetime.utcnow() - timedelta(days=days)
    rows = conn.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.risk_tier,
            McpServerRegistry.meta,
        ).where(McpServerRegistry.last_seen >= cutoff)
    ).all()

    result = compute_meta_key_distribution(rows)
    return {
        "days": days,
        "total_servers": result["total_servers"],
        "keys": result["keys"],
        "keys_per_server_avg": result["keys_per_server_avg"],
    }
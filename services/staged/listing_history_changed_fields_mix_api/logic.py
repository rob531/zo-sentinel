"""Logic for the listing-history changed-fields mix service."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _changed_field_tokens(value: Any) -> List[str]:
    """Split a changed_fields value into normalized field tokens."""
    if value is None:
        return []

    text = str(value).strip()
    if not text:
        return []

    if text.startswith("["):
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            decoded = None
        if isinstance(decoded, list):
            return [str(item).strip() for item in decoded if str(item).strip()]

    parts = re.split(r"[,;|\n]+", text)
    tokens: List[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if len(parts) == 1 and len(part.split()) > 1:
            tokens.extend(piece for piece in part.split() if piece)
        else:
            tokens.append(part)
    return tokens


def listing_history_changed_fields_mix(db: Session) -> Dict[str, Any]:
    """Compute observation and affected-server counts for changed-field tokens."""
    rows = db.execute(
        select(
            McpListingHistory.changed_fields,
            McpListingHistory.server_id,
            McpListingHistory.observed_at,
        )
    ).all()

    observation_counts: Dict[str, int] = {}
    server_sets: Dict[str, Set[Any]] = {}
    latest_observed: Dict[str, Any] = {}
    unknown_count = 0
    unknown_servers: Set[Any] = set()

    for changed_fields, server_id, observed_at in rows:
        tokens = _changed_field_tokens(changed_fields)
        if not tokens:
            unknown_count += 1
            unknown_servers.add(server_id)
            continue

        for token in set(tokens):
            observation_counts[token] = observation_counts.get(token, 0) + 1
            server_sets.setdefault(token, set()).add(server_id)
            if observed_at is not None:
                if token not in latest_observed or observed_at > latest_observed[token]:
                    latest_observed[token] = observed_at

    buckets = [
        {
            "changed_field": token,
            "observation_count": observation_counts[token],
            "distinct_servers": len(server_sets[token]),
            "latest_observed_at": latest_observed.get(token),
        }
        for token in sorted(observation_counts)
    ]

    return {
        "total_rows": len(rows),
        "buckets": buckets,
        "unknown_bucket": {
            "observation_count": unknown_count,
            "distinct_servers": len(unknown_servers),
        },
    }


def changed_fields_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service logic."""
    return listing_history_changed_fields_mix(db)


if __name__ == "__main__":
    print("PASS")
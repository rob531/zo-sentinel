"""logic.py -- the service's data/computation layer (one concern, one file).

Reads authoritative application data through the real SQLAlchemy session and
returns the adapter/model breakdown used by the scoring dashboard.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore


def adapter_variant_breakdown(db: Session) -> Dict[str, Any]:
    """Return scoring variants and their adapter SHA prefix distribution."""
    statement = (
        select(
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.adapter_sha256,
            McpLlmAxisScore.decision_rule_version,
            func.count().label("n"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label("servers"),
            func.min(McpLlmAxisScore.scored_at).label("first_seen"),
            func.max(McpLlmAxisScore.scored_at).label("last_seen"),
            func.count(func.distinct(McpLlmAxisScore.axis_name)).label("axes"),
        )
        .group_by(
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.adapter_sha256,
            McpLlmAxisScore.decision_rule_version,
        )
        .order_by(func.count().desc())
    )

    rows = db.execute(statement).all()
    variants = []
    prefix_counts: Counter[str] = Counter()
    total_rows = 0

    for row in rows:
        adapter_sha256 = row.adapter_sha256
        if adapter_sha256 is None or not adapter_sha256.strip():
            prefix = "missing"
        else:
            prefix = adapter_sha256[:8]

        count = int(row.n)
        total_rows += count
        prefix_counts[prefix] += count
        variants.append(
            {
                "model_version": row.model_version,
                "adapter_sha256": adapter_sha256,
                "adapter_sha256_prefix": prefix,
                "decision_rule_version": row.decision_rule_version,
                "n": count,
                "servers": int(row.servers),
                "axes": int(row.axes),
                "first_seen": row.first_seen,
                "last_seen": row.last_seen,
            }
        )

    return {
        "total_rows": total_rows,
        "variants": variants,
        "sha_prefix_mix": [
            {"prefix": prefix, "n": count}
            for prefix, count in prefix_counts.items()
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
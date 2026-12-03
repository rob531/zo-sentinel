"""logic.py -- data/computation for the escalated_to_outcome_api service.

Provides a single pure function that operates over a SQLAlchemy Session.
All queries are performed against the real application models; no stub
tables or in‑memory databases are introduced.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore, McpServerRegistry


def get_escalated_to_outcome(db: Session) -> Dict[str, object]:
    """
    Return a summary of escalated LLM axis scores.

    The result shape matches the contract expected by the router:

    {
        "total_escalated": int,
        "by_axis": [
            {
                "axis_name": str,
                "escalated_to": str,
                "rows": int,
                "servers": int,
            },
            ...
        ],
        "by_escalated_to": [
            {
                "escalated_to": str,
                "rows": int,
                "servers": int,
                "tier_mix": {"<risk_tier>": int, ...},
            },
            ...
        ],
    }
    """
    # ------------------------------------------------------------------
    # Total number of escalated rows
    # ------------------------------------------------------------------
    total_stmt = (
        select(func.count())
        .select_from(McpLlmAxisScore)
        .where(McpLlmAxisScore.escalated.is_(True))
    )
    total_escalated: int = db.execute(total_stmt).scalar_one()

    # ------------------------------------------------------------------
    # Group by (axis_name, escalated_to)
    # ------------------------------------------------------------------
    axis_stmt = (
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated_to,
            func.count().label("rows"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label("servers"),
        )
        .where(McpLlmAxisScore.escalated.is_(True))
        .group_by(McpLlmAxisScore.axis_name, McpLlmAxisScore.escalated_to)
    )
    axis_rows = db.execute(axis_stmt).all()
    by_axis: List[Dict[str, object]] = [
        {
            "axis_name": axis_name,
            "escalated_to": escalated_to,
            "rows": int(rows),
            "servers": int(servers),
        }
        for axis_name, escalated_to, rows, servers in axis_rows
    ]

    # ------------------------------------------------------------------
    # Group by escalated_to (rows + distinct servers)
    # ------------------------------------------------------------------
    esc_stmt = (
        select(
            McpLlmAxisScore.escalated_to,
            func.count().label("rows"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label("servers"),
        )
        .where(McpLlmAxisScore.escalated.is_(True))
        .group_by(McpLlmAxisScore.escalated_to)
    )
    esc_rows = db.execute(esc_stmt).all()

    # ------------------------------------------------------------------
    # Tier mix per escalated_to
    # ------------------------------------------------------------------
    tier_stmt = (
        select(
            McpLlmAxisScore.escalated_to,
            McpServerRegistry.risk_tier,
            func.count(func.distinct(McpLlmAxisScore.server_id)).label("cnt"),
        )
        .join(
            McpServerRegistry,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
        .where(McpLlmAxisScore.escalated.is_(True))
        .group_by(McpLlmAxisScore.escalated_to, McpServerRegistry.risk_tier)
    )
    tier_rows = db.execute(tier_stmt).all()

    tier_map: Dict[str, Dict[str, int]] = {}
    for escalated_to, tier, cnt in tier_rows:
        esc_key = escalated_to or "unknown"
        tier_key = tier or "unknown"
        tier_map.setdefault(esc_key, {})[tier_key] = int(cnt)

    by_escalated_to: List[Dict[str, object]] = []
    for escalated_to, rows, servers in esc_rows:
        esc_key = escalated_to or "unknown"
        by_escalated_to.append(
            {
                "escalated_to": escalated_to,
                "rows": int(rows),
                "servers": int(servers),
                "tier_mix": tier_map.get(esc_key, {}),
            }
        )

    return {
        "total_escalated": int(total_escalated),
        "by_axis": by_axis,
        "by_escalated_to": by_escalated_to,
    }
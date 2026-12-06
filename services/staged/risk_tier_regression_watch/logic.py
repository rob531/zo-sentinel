"""services/staged/risk_tier_regression_watch/logic.py

Data/computation layer for the risk_tier_regression_watch service.

Provides pure functions that operate over a SQLAlchemy Session (from app.db)
so the router can stay thin and the contract test can inject an in‑memory
SQLite session.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore, McpServerRegistry


def tier_from_p_top(p_top: float) -> str:
    """Map a p_top probability to a risk tier string."""
    if p_top >= 0.80:
        return "critical"
    if p_top >= 0.60:
        return "high"
    if p_top >= 0.40:
        return "medium"
    if p_top >= 0.20:
        return "low"
    return "info"


def compare_rows(
    current: McpLlmAxisScore,
    previous: Optional[McpLlmAxisScore],
    registry: Optional[McpServerRegistry],
) -> Dict[str, Any]:
    """
    Build the response dict for a single server.

    Parameters
    ----------
    current: the newest overall_risk row for the server
    previous: the newest overall_risk row at least N days older (or None)
    registry: optional server registry row for display metadata

    Returns
    -------
    dict matching the API response schema for one server.
    """
    current_p_top = float(current.p_top)
    previous_p_top = float(previous.p_top) if previous else 0.0

    delta = current_p_top - previous_p_top

    if previous is None:
        direction = "unchanged"
    elif delta > 0:
        direction = "worsened"
    elif delta < 0:
        direction = "improved"
    else:
        direction = "unchanged"

    # current tier source & value
    if registry and registry.risk_tier:
        current_tier = registry.risk_tier
        current_tier_source = "registry"
    else:
        current_tier = tier_from_p_top(current_p_top)
        current_tier_source = "derived"

    # previous tier (derived only)
    previous_tier = tier_from_p_top(previous_p_top) if previous else None

    return {
        "server_id": str(current.server_id),
        "name": registry.name if registry else "",
        "current_tier": current_tier,
        "previous_tier": previous_tier,
        "previous_p_top": previous_p_top,
        "current_p_top": current_p_top,
        "delta": delta,
        "direction": direction,
        "current_tier_source": current_tier_source,
    }


def fetch_regressions(
    db: Session, days: int = 30, limit: int = 100
) -> List[Dict[str, Any]]:
    """
    Retrieve servers whose overall_risk tier changed over the past ``days``.

    The function:
    * selects the newest ``overall_risk`` row per server,
    * selects the newest ``overall_risk`` row per server with ``scored_at``
      at least ``days`` ago,
    * left‑joins the two sets together,
    * enriches with registry data,
    * computes delta/direction,
    * sorts by absolute delta descending,
    * applies the ``limit``.
    """
    cutoff: datetime = datetime.utcnow() - timedelta(days=days)

    # newest overall_risk per server (current)
    cur_sub = (
        select(
            McpLlmAxisScore.server_id,
            func.max(McpLlmAxisScore.scored_at).label("max_at"),
        )
        .where(McpLlmAxisScore.axis_name == "overall_risk")
        .group_by(McpLlmAxisScore.server_id)
        .subquery()
    )
    cur_rows = (
        select(McpLlmAxisScore)
        .join(
            cur_sub,
            (McpLlmAxisScore.server_id == cur_sub.c.server_id)
            & (McpLlmAxisScore.scored_at == cur_sub.c.max_at),
        )
        .subquery()
    )

    # newest overall_risk per server older than cutoff (previous)
    prev_sub = (
        select(
            McpLlmAxisScore.server_id,
            func.max(McpLlmAxisScore.scored_at).label("prev_at"),
        )
        .where(
            (McpLlmAxisScore.axis_name == "overall_risk")
            & (McpLlmAxisScore.scored_at <= cutoff)
        )
        .group_by(McpLlmAxisScore.server_id)
        .subquery()
    )
    prev_rows = (
        select(McpLlmAxisScore)
        .join(
            prev_sub,
            (McpLlmAxisScore.server_id == prev_sub.c.server_id)
            & (McpLlmAxisScore.scored_at == prev_sub.c.prev_at),
        )
        .subquery()
    )

    # join current, previous (left), and registry
    stmt = (
        select(
            cur_rows.c.server_id,
            cur_rows.c.p_top.label("cur_p_top"),
            cur_rows.c.scored_at.label("cur_scored_at"),
            prev_rows.c.p_top.label("prev_p_top"),
            prev_rows.c.scored_at.label("prev_scored_at"),
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
        .select_from(cur_rows)
        .outerjoin(
            prev_rows,
            cur_rows.c.server_id == prev_rows.c.server_id,
        )
        .outerjoin(
            McpServerRegistry,
            cur_rows.c.server_id == McpServerRegistry.server_id,
        )
        .order_by(func.abs(cur_rows.c.p_top - func.coalesce(prev_rows.c.p_top, 0)).desc())
        .limit(limit)
    )

    results = db.execute(stmt).all()

    out: List[Dict[str, Any]] = []
    for row in results:
        # Reconstruct ORM objects for compare_rows convenience
        cur_obj = McpLlmAxisScore(
            server_id=row.server_id,
            p_top=row.cur_p_top,
            axis_name="overall_risk",
            scored_at=row.cur_scored_at,
            model_version="",  # placeholder; not used in comparison
        )
        prev_obj = (
            McpLlmAxisScore(
                server_id=row.server_id,
                p_top=row.prev_p_top,
                axis_name="overall_risk",
                scored_at=row.prev_scored_at,
                model_version="",
            )
            if row.prev_p_top is not None
            else None
        )
        registry_obj = (
            McpServerRegistry(
                server_id=row.server_id,
                name=row.name,
                risk_tier=row.risk_tier,
            )
            if row.name is not None
            else None
        )
        out.append(compare_rows(cur_obj, prev_obj, registry_obj))

    return out
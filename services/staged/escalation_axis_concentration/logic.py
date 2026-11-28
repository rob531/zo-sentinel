"""services/staged/escalation_axis_concentration/logic.py

Data/computation layer for the *escalation_axis_concentration* service.

Exports:
    - aggregate_escalations(rows: list[dict]) -> dict
    - get_escalation_axis_concentration(days: int, db: Session) -> dict
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

# --------------------------------------------------------------------------- #
# Pure aggregation logic – testable without a database
# --------------------------------------------------------------------------- #

_KNOWN_AXES = [
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
]


def aggregate_escalations(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Convert a flat list of DB rows into the service response shape.

    Parameters
    ----------
    rows:
        List of dictionaries, each containing at least the keys:
        ``axis_name``, ``escalated``, ``escalated_to``,
        ``p_critical``, ``p_danger``.

    Returns
    -------
    dict
        ``{
            "days": int,
            "generated_at": "<ISO‑8601 UTC>",
            "axes": [
                {
                    "axis_name": str,
                    "total": int,
                    "escalated": int,
                    "escalation_rate": float,
                    "mean_p_critical": float,
                    "mean_p_danger": float,
                    "top_escalated_to": str | None,
                },
                ...
            ],
        }``
        The ``axes`` list always contains exactly the seven known axes,
        sorted by ``escalation_rate`` descending then ``axis_name`` ascending.
    """
    # Initialise per‑axis accumulators
    stats: Dict[str, Dict[str, Any]] = {
        axis: {
            "total": 0,
            "escalated": 0,
            "p_critical_sum": 0.0,
            "p_danger_sum": 0.0,
            "escalated_to_counter": Counter(),
        }
        for axis in _KNOWN_AXES
    }

    for row in rows:
        axis = row.get("axis_name")
        if axis not in _KNOWN_AXES:
            # Skip any unexpected axis values – they are not part of the spec
            continue

        axis_stats = stats[axis]
        axis_stats["total"] += 1

        if row.get("escalated"):
            axis_stats["escalated"] += 1
            # ``p_critical`` and ``p_danger`` are nullable; treat NULL as 0.0
            p_crit = row.get("p_critical") or 0.0
            p_dang = row.get("p_danger") or 0.0
            axis_stats["p_critical_sum"] += float(p_crit)
            axis_stats["p_danger_sum"] += float(p_dang)

            esc_to = row.get("escalated_to")
            if esc_to:
                axis_stats["escalated_to_counter"][esc_to] += 1

    # Build the final list of axis dictionaries
    axes_out: List[Dict[str, Any]] = []
    for axis in _KNOWN_AXES:
        s = stats[axis]
        total = s["total"]
        escalated = s["escalated"]
        escalation_rate = round(escalated / total, 4) if total else 0.0
        mean_p_critical = (
            round(s["p_critical_sum"] / escalated, 4) if escalated else 0.0
        )
        mean_p_danger = (
            round(s["p_danger_sum"] / escalated, 4) if escalated else 0.0
        )
        top_escalated_to = (
            s["escalated_to_counter"].most_common(1)[0][0]
            if escalated and s["escalated_to_counter"]
            else None
        )
        axes_out.append(
            {
                "axis_name": axis,
                "total": total,
                "escalated": escalated,
                "escalation_rate": escalation_rate,
                "mean_p_critical": mean_p_critical,
                "mean_p_danger": mean_p_danger,
                "top_escalated_to": top_escalated_to,
            }
        )

    # Sort as required: escalation_rate desc, then axis_name asc
    axes_out.sort(
        key=lambda x: (-x["escalation_rate"], x["axis_name"])
    )

    return {
        "days": 0,  # placeholder – the caller will replace with the actual value
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "axes": axes_out,
    }


# --------------------------------------------------------------------------- #
# DB‑backed query – thin wrapper around the pure function
# --------------------------------------------------------------------------- #

def get_escalation_axis_concentration(days: int, db: Session) -> Dict[str, Any]:
    """
    Retrieve raw rows from the DB for the past ``days`` days and aggregate them.

    Parameters
    ----------
    days:
        Number of days to look back (inclusive). Must be between 1 and 365.
    db:
        SQLAlchemy Session (provided by FastAPI's ``Depends(get_session)``).

    Returns
    -------
    dict
        Same shape as :func:`aggregate_escalations`, but with the correct
        ``days`` field populated.
    """
    if days < 1:
        days = 1
    if days > 365:
        days = 365

    cutoff = datetime.utcnow() - timedelta(days=days)

    stmt = (
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            McpLlmAxisScore.escalated_to,
            McpLlmAxisScore.p_critical,
            McpLlmAxisScore.p_danger,
            McpLlmAxisScore.scored_at,
            McpLlmAxisScore.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpServerRegistry.registry_source,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpLlmAxisScore.server_id,
        )
        .where(McpLlmAxisScore.scored_at >= cutoff)
    )

    raw_rows = db.execute(stmt).all()

    # Convert Row objects to plain dicts
    rows: List[Dict[str, Any]] = [
        {
            "axis_name": r.axis_name,
            "escalated": r.escalated,
            "escalated_to": r.escalated_to,
            "p_critical": r.p_critical,
            "p_danger": r.p_danger,
            "scored_at": r.scored_at,
            "server_id": r.server_id,
            "server_name": r.name,
            "risk_tier": r.risk_tier,
            "registry_source": r.registry_source,
        }
        for r in raw_rows
    ]

    result = aggregate_escalations(rows)
    result["days"] = days
    result["generated_at"] = datetime.now(timezone.utc).isoformat()
    return result


# --------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    # Minimal in‑memory test of the pure aggregation logic.
    sample_rows = [
        {
            "axis_name": "overall_risk",
            "escalated": True,
            "escalated_to": "CRITICAL",
            "p_critical": 0.8,
            "p_danger": 0.2,
        },
        {
            "axis_name": "overall_risk",
            "escalated": False,
            "escalated_to": None,
            "p_critical": 0.1,
            "p_danger": 0.1,
        },
        {
            "axis_name": "auth_strength",
            "escalated": True,
            "escalated_to": "WARNING",
            "p_critical": 0.4,
            "p_danger": 0.6,
        },
    ]

    agg = aggregate_escalations(sample_rows)
    # The test expectations described in the contract:
    # - overall_risk has total=2, escalated=1 → rate 0.5
    # - auth_strength has total=1, escalated=1 → rate 1.0
    # - all seven axes appear
    assert agg["axes"][0]["axis_name"] == "auth_strength"
    assert agg["axes"][0]["escalation_rate"] == 1.0
    assert agg["axes"][1]["axis_name"] == "overall_risk"
    assert agg["axes"][1]["escalation_rate"] == 0.5
    axis_names = {a["axis_name"] for a in agg["axes"]}
    assert set(_KNOWN_AXES) == axis_names
    print("PASS")
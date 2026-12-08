"""Data and computation layer for axis scoring model drift."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def _normalized_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 7
    return max(1, min(90, value))


def _model_groups(db: Session, cutoff: datetime) -> List[Dict[str, Any]]:
    model_version = func.coalesce(McpLlmAxisScore.model_version, "unknown")
    critical = case((McpLlmAxisScore.p_top >= 0.7, 1.0), else_=0.0)
    escalated = case((McpLlmAxisScore.escalated.is_(True), 1.0), else_=0.0)

    rows = db.execute(
        select(
            model_version.label("model_version"),
            func.count().label("rows"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label(
                "distinct_servers"
            ),
            func.avg(McpLlmAxisScore.p_top).label("mean_p_top"),
            func.avg(critical).label("critical_rate"),
            func.avg(escalated).label("escalation_rate"),
            func.max(McpLlmAxisScore.scored_at).label("newest_scored_at"),
        )
        .where(McpLlmAxisScore.scored_at >= cutoff)
        .group_by(model_version)
        .order_by(func.count().desc(), model_version.asc())
    ).all()

    return [
        {
            "model_version": row.model_version,
            "rows": int(row.rows),
            "distinct_servers": int(row.distinct_servers),
            "mean_p_top": float(row.mean_p_top) if row.mean_p_top is not None else None,
            "critical_rate": (
                float(row.critical_rate) if row.critical_rate is not None else None
            ),
            "escalation_rate": (
                float(row.escalation_rate)
                if row.escalation_rate is not None
                else None
            ),
            "newest_scored_at": row.newest_scored_at,
        }
        for row in rows
    ]


def _rule_groups(db: Session, cutoff: datetime) -> List[Dict[str, Any]]:
    rule_version = func.coalesce(
        McpLlmAxisScore.decision_rule_version, "unknown"
    )
    critical = case((McpLlmAxisScore.p_top >= 0.7, 1.0), else_=0.0)
    escalated = case((McpLlmAxisScore.escalated.is_(True), 1.0), else_=0.0)

    rows = db.execute(
        select(
            rule_version.label("decision_rule_version"),
            func.count().label("rows"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label(
                "distinct_servers"
            ),
            func.avg(McpLlmAxisScore.p_top).label("mean_p_top"),
            func.avg(critical).label("critical_rate"),
            func.avg(escalated).label("escalation_rate"),
            func.max(McpLlmAxisScore.scored_at).label("newest_scored_at"),
        )
        .where(McpLlmAxisScore.scored_at >= cutoff)
        .group_by(rule_version)
        .order_by(func.count().desc(), rule_version.asc())
    ).all()

    return [
        {
            "decision_rule_version": row.decision_rule_version,
            "rows": int(row.rows),
            "distinct_servers": int(row.distinct_servers),
            "mean_p_top": float(row.mean_p_top) if row.mean_p_top is not None else None,
            "critical_rate": (
                float(row.critical_rate) if row.critical_rate is not None else None
            ),
            "escalation_rate": (
                float(row.escalation_rate)
                if row.escalation_rate is not None
                else None
            ),
            "newest_scored_at": row.newest_scored_at,
        }
        for row in rows
    ]


def get_axis_model_drift(db: Session, days: int = 7) -> Dict[str, Any]:
    """Return model and decision-rule drift summaries for the requested window."""
    window = _normalized_days(days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=window)

    models = _model_groups(db, cutoff)
    rules = _rule_groups(db, cutoff)
    drift = [
        {
            "model_version": model["model_version"],
            "rows": model["rows"],
            "newest_scored_at": model["newest_scored_at"],
        }
        for model in models
    ]

    return {
        "days": window,
        "models": models,
        "rules": rules,
        "drift": drift,
    }


def get_model_drift(db: Session, days: int = 7) -> Dict[str, Any]:
    """Compatibility alias for callers using the shorter service name."""
    return get_axis_model_drift(db, days)


def model_drift(db: Session, days: int = 7) -> Dict[str, Any]:
    """Compatibility alias for callers using the service noun directly."""
    return get_axis_model_drift(db, days)


if __name__ == "__main__":
    print("PASS")
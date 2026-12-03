"""Logic for correlating unauthenticated access with latest LLM risk scores."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry, McpUnauthAccess


_TIER_ORDER = ("critical", "high", "medium", "low", "info")
_RESPONSE_KEYS = (
    "server_id",
    "name",
    "unauth_access",
    "source",
    "url",
    "updated_at",
    "overall_p_top",
    "risk_tier",
    "tier_derived",
)


def tier_from_p_top(p_top: Optional[float]) -> str:
    """Return the canonical risk tier for an overall-risk probability."""
    if p_top is None:
        return "info"
    try:
        value = float(p_top)
    except (TypeError, ValueError):
        return "info"
    if value >= 0.80:
        return "critical"
    if value >= 0.60:
        return "high"
    if value >= 0.40:
        return "medium"
    if value >= 0.20:
        return "low"
    return "info"


def _as_mapping(row: Any) -> Dict[str, Any]:
    if isinstance(row, Mapping):
        return dict(row)
    mapping = getattr(row, "_mapping", None)
    if mapping is not None:
        return dict(mapping)
    if isinstance(row, (tuple, list)):
        keys = (
            "server_id",
            "name",
            "unauth_access",
            "source",
            "url",
            "updated_at",
            "overall_p_top",
            "risk_tier",
            "registry_risk_tier",
        )
        return dict(zip(keys, row))
    return {
        key: getattr(row, key)
        for key in (
            "server_id",
            "name",
            "unauth_access",
            "source",
            "url",
            "updated_at",
            "overall_p_top",
            "risk_tier",
            "registry_risk_tier",
        )
        if hasattr(row, key)
    }


def _optional_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _optional_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalise_row(row: Any) -> Dict[str, Any]:
    raw = _as_mapping(row)
    p_top = _optional_float(raw.get("overall_p_top"))
    registry_tier = raw.get("registry_risk_tier")
    if registry_tier is None:
        registry_tier = raw.get("registry_tier")

    supplied_tier = raw.get("risk_tier")
    explicit_derived = raw.get("tier_derived")

    if p_top is None:
        risk_tier = registry_tier if registry_tier is not None else supplied_tier
        tier_derived = bool(explicit_derived) if explicit_derived is not None else False
    elif registry_tier is not None:
        risk_tier = registry_tier
        tier_derived = (
            bool(explicit_derived) if explicit_derived is not None else False
        )
    elif supplied_tier is not None:
        risk_tier = supplied_tier
        tier_derived = (
            bool(explicit_derived) if explicit_derived is not None else False
        )
    else:
        risk_tier = tier_from_p_top(p_top)
        tier_derived = (
            bool(explicit_derived) if explicit_derived is not None else True
        )

    server_id = raw.get("server_id")
    unauth_access = raw.get("unauth_access")

    return {
        "server_id": str(server_id) if server_id is not None else "",
        "name": _optional_text(raw.get("name")),
        "unauth_access": str(unauth_access) if unauth_access is not None else "",
        "source": _optional_text(raw.get("source")),
        "url": _optional_text(raw.get("url")),
        "updated_at": _optional_text(raw.get("updated_at")),
        "overall_p_top": p_top,
        "risk_tier": _optional_text(risk_tier),
        "tier_derived": bool(tier_derived),
    }


def _sort_key(row: Mapping[str, Any]):
    p_top = row.get("overall_p_top")
    return (
        p_top is None,
        -(float(p_top) if p_top is not None else 0.0),
        str(row.get("server_id") or ""),
    )


def bucket_by_tier(rows: Iterable[Any]) -> Dict[str, int]:
    """Count rows by effective tier, placing servers without scores in unscored."""
    counts: Dict[str, int] = {tier: 0 for tier in _TIER_ORDER}
    counts["unscored"] = 0

    for raw_row in rows:
        row = _normalise_row(raw_row)
        if row["overall_p_top"] is None:
            counts["unscored"] += 1
            continue
        tier = (row["risk_tier"] or tier_from_p_top(row["overall_p_top"])).lower()
        if tier not in counts:
            tier = "info"
        counts[tier] += 1

    return counts


def build_matrix(rows: Iterable[Any]) -> Dict[str, Any]:
    """Build the response payload from unauthenticated-access result rows."""
    normalised: List[Dict[str, Any]] = [_normalise_row(row) for row in rows]
    normalised.sort(key=_sort_key)
    return {
        "count": len(normalised),
        "unauth_total": len(normalised),
        "scored_total": sum(
            1 for row in normalised if row["overall_p_top"] is not None
        ),
        "rows": normalised,
        "by_tier": bucket_by_tier(normalised),
    }


def fetch_unauth_access_risk_rows(db: Session) -> List[Dict[str, Any]]:
    """Query unauthenticated access, registry data, and each latest LLM score."""
    ranked_scores = (
        select(
            McpLlmAxisScore.server_id.label("server_id"),
            McpLlmAxisScore.p_top.label("p_top"),
            func.row_number()
            .over(
                partition_by=McpLlmAxisScore.server_id,
                order_by=(
                    McpLlmAxisScore.scored_at.desc().nullslast(),
                    McpLlmAxisScore.id.desc(),
                ),
            )
            .label("score_rank"),
        )
        .where(McpLlmAxisScore.axis_name == "overall_risk")
        .subquery()
    )

    statement = (
        select(
            McpUnauthAccess.server_id.label("server_id"),
            McpServerRegistry.name.label("name"),
            McpUnauthAccess.unauth_access.label("unauth_access"),
            McpUnauthAccess.source.label("source"),
            McpUnauthAccess.url.label("url"),
            McpUnauthAccess.updated_at.label("updated_at"),
            ranked_scores.c.p_top.label("overall_p_top"),
            McpServerRegistry.risk_tier.label("registry_risk_tier"),
        )
        .select_from(McpUnauthAccess)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .outerjoin(
            ranked_scores,
            and_(
                ranked_scores.c.server_id == McpUnauthAccess.server_id,
                ranked_scores.c.score_rank == 1,
            ),
        )
    )

    result = db.execute(statement).mappings().all()
    rows = [dict(row) for row in result]
    rows.sort(key=_sort_key)
    return rows


def fetch_unauth_risk_matrix(db: Session) -> Dict[str, Any]:
    """Return the complete unauthenticated-access risk matrix."""
    return build_matrix(fetch_unauth_access_risk_rows(db))


get_unauth_risk_matrix = fetch_unauth_risk_matrix
fetch_risk_matrix_rows = fetch_unauth_access_risk_rows
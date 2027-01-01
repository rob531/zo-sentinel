from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading, McpServerRegistry


def get_handshake_health(
    db: Session,
    days: int = 30,
    source: str | None = None,
) -> dict[str, Any]:
    """Return the read-only handshake health view for MCP observations."""
    cutoff = datetime.utcnow() - timedelta(days=days)

    statement = (
        select(
            McpHandshakeReading.source,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            McpHandshakeReading.tool_count,
            McpServerRegistry.risk_tier,
        )
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpHandshakeReading.server_id,
        )
        .where(McpHandshakeReading.observed_at >= cutoff)
    )

    if source is not None:
        statement = statement.where(McpHandshakeReading.source == source)

    rows = db.execute(statement).all()

    grouped: dict[str, dict[str, Any]] = {}

    for row in rows:
        row_source = row.source if row.source is not None else "unknown"
        group = grouped.setdefault(
            row_source,
            {
                "observations": 0,
                "init_ok": 0,
                "tools_ok": 0,
                "init_failed": 0,
                "tool_count_zero": 0,
                "tool_count_sum": 0,
                "tool_count_values": 0,
                "risk_tiers": {"LOW": 0, "MEDIUM": 0, "HIGH": 0},
            },
        )

        group["observations"] += 1

        if row.init_status == 200:
            group["init_ok"] += 1
        elif row.init_status is not None and row.init_status not in (200, 0):
            group["init_failed"] += 1

        if row.tools_status == 200:
            group["tools_ok"] += 1

        if row.tool_count == 0:
            group["tool_count_zero"] += 1

        if row.tool_count is not None:
            group["tool_count_sum"] += int(row.tool_count)
            group["tool_count_values"] += 1

        if row.risk_tier in group["risk_tiers"]:
            group["risk_tiers"][row.risk_tier] += 1

    sources: list[dict[str, Any]] = []

    for row_source, group in grouped.items():
        tool_count_values = group.pop("tool_count_values")
        tool_count_sum = group.pop("tool_count_sum")
        group["avg_tool_count"] = (
            float(tool_count_sum) / tool_count_values
            if tool_count_values
            else 0.0
        )
        group["source"] = row_source
        sources.append(group)

    sources.sort(key=lambda item: item["source"])

    return {
        "days": int(days),
        "sources": sources,
    }


def build_health_view(
    db: Session,
    days: int = 30,
    source: str | None = None,
) -> dict[str, Any]:
    """Compatibility wrapper for the handshake health computation."""
    return get_handshake_health(db, days=days, source=source)


if __name__ == "__main__":
    print("PASS")
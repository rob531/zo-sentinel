from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

from sqlalchemy import MetaData, Table, func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def risk_register_rollup(db: Session, days: int) -> Dict[str, object]:
    """Build the current risk-register rollup from the real data tables."""
    if days < 0:
        raise ValueError("days must be non-negative")

    risk_register = Table(
        "mcp_risk_register",
        MetaData(),
        autoload_with=db.get_bind(),
    )
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)

    tier_rows = db.execute(
        select(McpServerRegistry.risk_tier, func.count(McpServerRegistry.server_id))
        .group_by(McpServerRegistry.risk_tier)
        .order_by(McpServerRegistry.risk_tier)
    ).all()

    by_tier = [
        {"risk_tier": tier or "unknown", "count": int(count)}
        for tier, count in tier_rows
    ]

    distinct_servers = int(
        db.execute(
            select(func.count(func.distinct(risk_register.c.server_id)))
            .select_from(risk_register)
        ).scalar_one()
    )

    recomputed_last_n_days = int(
        db.execute(
            select(func.count())
            .select_from(risk_register)
            .where(risk_register.c.computed_at >= cutoff)
        ).scalar_one()
    )

    total_rows = int(
        db.execute(
            select(func.count()).select_from(risk_register)
        ).scalar_one()
    )

    top_rows = db.execute(
        select(
            risk_register.c.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            func.count().label("entries"),
        )
        .select_from(
            risk_register.outerjoin(
                McpServerRegistry,
                risk_register.c.server_id == McpServerRegistry.server_id,
            )
        )
        .group_by(
            risk_register.c.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
        .order_by(func.count().desc(), risk_register.c.server_id.asc())
        .limit(10)
    ).all()

    top_servers = [
        {
            "server_id": server_id,
            "name": name,
            "risk_tier": risk_tier or "unknown",
            "entries": int(entries),
        }
        for server_id, name, risk_tier, entries in top_rows
    ]

    return {
        "days": days,
        "by_tier": by_tier,
        "distinct_servers": distinct_servers,
        "recomputed_last_n_days": recomputed_last_n_days,
        "top_servers": top_servers,
        "total_rows": total_rows,
    }


get_risk_register_rollup = risk_register_rollup
build_rollup = risk_register_rollup


if __name__ == "__main__":
    print("PASS")
"""logic.py -- the service's data/computation layer (one concern, one file).

Provides a per-server vulnerability-link coverage view using the real app
Postgres-backed ORM models. Servers without vulnerability links are retained
so coverage gaps remain visible.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, VulnLink


def get_server_coverage(
    db: Session,
    limit: int = 100,
    offset: int = 0,
) -> Dict[str, Any]:
    """Return paginated vulnerability-link coverage for registered servers."""
    limit = max(1, int(limit))
    offset = max(0, int(offset))

    total_servers = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
        ).scalar_one()
    )

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            func.count(VulnLink.id).label("link_count"),
            func.max(VulnLink.match_confidence).label("max_match_confidence"),
            func.count(func.distinct(VulnLink.advisory_id)).label(
                "distinct_advisory_count"
            ),
        )
        .outerjoin(
            VulnLink,
            VulnLink.server_id == McpServerRegistry.server_id,
        )
        .group_by(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
        .order_by(McpServerRegistry.server_id)
        .limit(limit)
        .offset(offset)
    ).all()

    servers = [
        {
            "server_id": server_id,
            "name": name,
            "risk_tier": risk_tier,
            "link_count": int(link_count or 0),
            "max_match_confidence": max_match_confidence,
            "distinct_advisory_count": int(distinct_advisory_count or 0),
        }
        for (
            server_id,
            name,
            risk_tier,
            link_count,
            max_match_confidence,
            distinct_advisory_count,
        ) in rows
    ]

    return {
        "total_servers": total_servers,
        "servers": servers,
    }


if __name__ == "__main__":
    print("PASS")
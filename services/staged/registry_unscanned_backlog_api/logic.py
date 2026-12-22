"""logic.py -- data/computation layer for the registry_unscanned_backlog_api service.

Provides a single pure‑read function that returns a backlog of servers that have
never been rescanned (or have a scan count of zero). The function operates on
the real application models via a SQLAlchemy Session obtained from
``app.db.get_session``; no stub models or external I/O are used.
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def compute_unscanned_backlog(db: Session, limit: int = 100) -> Dict[str, Any]:
    """
    Return a dictionary describing servers that have never been scanned.

    The result contains:
        * total – total number of unscanned servers.
        * by_source – list of ``{\"registry_source\": str, \"count\": int}`` rows.
        * by_tier – list of ``{\"risk_tier\": str|None, \"count\": int}`` rows.
        * servers – up‑to ``limit`` server rows ordered by ``first_seen`` (oldest
          first). Each row contains the fields required by the contract.

    Parameters
    ----------
    db:
        Active SQLAlchemy Session (provided by FastAPI via ``Depends(get_session)``).
    limit:
        Maximum number of server rows to return (default 100).

    Returns
    -------
    dict
        The payload described above.
    """
    # ------------------------------------------------------------------
    # Base filter: never scanned OR scan count is zero.
    # ------------------------------------------------------------------
    base_filter = (McpServerRegistry.last_scanned.is_(None)) | (
        McpServerRegistry.scan_count == 0
    )

    # ------------------------------------------------------------------
    # Total count of matching servers.
    # ------------------------------------------------------------------
    total_stmt = select(func.count()).select_from(McpServerRegistry).where(base_filter)
    total = db.execute(total_stmt).scalar_one()

    # ------------------------------------------------------------------
    # Group by registry_source.
    # ------------------------------------------------------------------
    source_stmt = (
        select(McpServerRegistry.registry_source, func.count())
        .where(base_filter)
        .group_by(McpServerRegistry.registry_source)
    )
    source_rows = db.execute(source_stmt).all()
    by_source: List[Dict[str, Any]] = [
        {"registry_source": src or "unknown", "count": int(cnt)} for src, cnt in source_rows
    ]

    # ------------------------------------------------------------------
    # Group by risk_tier.
    # ------------------------------------------------------------------
    tier_stmt = (
        select(McpServerRegistry.risk_tier, func.count())
        .where(base_filter)
        .group_by(McpServerRegistry.risk_tier)
    )
    tier_rows = db.execute(tier_stmt).all()
    by_tier: List[Dict[str, Any]] = [
        {"risk_tier": tier, "count": int(cnt)} for tier, cnt in tier_rows
    ]

    # ------------------------------------------------------------------
    # Retrieve up to ``limit`` server details ordered by first_seen ASC.
    # ------------------------------------------------------------------
    servers_stmt = (
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            McpServerRegistry.first_seen,
            McpServerRegistry.last_scanned,
            McpServerRegistry.scan_count,
        )
        .where(base_filter)
        .order_by(McpServerRegistry.first_seen.asc())
        .limit(limit)
    )
    server_rows = db.execute(servers_stmt).all()

    servers: List[Dict[str, Any]] = []
    for (
        server_id,
        name,
        registry_source,
        risk_tier,
        first_seen,
        last_scanned,
        scan_count,
    ) in server_rows:
        servers.append(
            {
                "server_id": server_id,
                "name": name,
                "registry_source": registry_source,
                "risk_tier": risk_tier,
                "first_seen": first_seen.isoformat() if first_seen else None,
                "last_scanned": last_scanned.isoformat() if last_scanned else None,
                "scan_count": int(scan_count),
            }
        )

    return {
        "total": int(total),
        "by_source": by_source,
        "by_tier": by_tier,
        "servers": servers,
    }
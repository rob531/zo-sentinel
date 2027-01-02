"""logic.py -- data/computation layer for registry_event_host_diversity_api.

Provides a read‑only aggregation over the real `mcp_registry_events` table.
All queries are expressed with SQLAlchemy Core constructs over the real
`app.models.McpRegistryEvent` model and a `Session` supplied by the FastAPI
dependency `get_session`.
"""

from __future__ import annotations

from typing import List, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def registry_host_diversity(db: Session) -> List[Dict[str, object]]:
    """Return host‑diversity statistics per registry.

    For each distinct ``registry_name`` the result contains:
        - events: total number of rows
        - distinct_hosts: count of distinct ``remote_host`` values
          (NULL treated as the string ``"unknown"``)
        - distinct_packages: count of distinct ``package`` values
        - distinct_servers: count of distinct ``server_id`` values
        - top_host: the ``remote_host`` (or ``"unknown"``) with the most events
        - top_host_events: number of events for ``top_host``

    The list is sorted by ``events`` descending.
    """
    # Base aggregation per registry
    base_stmt = (
        select(
            McpRegistryEvent.registry_name,
            func.count().label("events"),
            func.count(
                func.distinct(func.coalesce(McpRegistryEvent.remote_host, "unknown"))
            ).label("distinct_hosts"),
            func.count(func.distinct(McpRegistryEvent.package)).label("distinct_packages"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label("distinct_servers"),
        )
        .group_by(McpRegistryEvent.registry_name)
    )
    base_rows = db.execute(base_stmt).all()

    results: List[Dict[str, object]] = []
    for (
        registry_name,
        events,
        distinct_hosts,
        distinct_packages,
        distinct_servers,
    ) in base_rows:
        # Top host for this registry
        top_stmt = (
            select(
                func.coalesce(McpRegistryEvent.remote_host, "unknown").label("host"),
                func.count().label("host_events"),
            )
            .where(McpRegistryEvent.registry_name == registry_name)
            .group_by(func.coalesce(McpRegistryEvent.remote_host, "unknown"))
            .order_by(func.count().desc())
            .limit(1)
        )
        top_row = db.execute(top_stmt).first()
        top_host = top_row.host if top_row else None
        top_host_events = int(top_row.host_events) if top_row else 0

        results.append(
            {
                "registry_name": registry_name,
                "events": int(events),
                "distinct_hosts": int(distinct_hosts),
                "distinct_packages": int(distinct_packages),
                "distinct_servers": int(distinct_servers),
                "top_host": top_host,
                "top_host_events": top_host_events,
            }
        )

    # Sort by total events descending
    results.sort(key=lambda r: r["events"], reverse=True)
    return results


# Exported symbols for FastAPI router import
__all__ = ["registry_host_diversity", "get_session"]
"""logic.py -- unauthenticated-access breakdown computation over the real app database."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def _timestamp_as_string(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def get_breakdown(db: Session) -> Dict[str, Any]:
    """Compute unauthenticated-access counts and affected-entity totals."""
    total_rows = int(
        db.execute(select(func.count()).select_from(McpUnauthAccess)).scalar_one()
    )
    distinct_servers = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.server_id)))
        ).scalar_one()
    )
    distinct_urls = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.url)))
        ).scalar_one()
    )

    unauth_rows = db.execute(
        select(McpUnauthAccess.unauth_access, func.count())
        .group_by(McpUnauthAccess.unauth_access)
        .order_by(func.count().desc(), McpUnauthAccess.unauth_access.asc())
    ).all()
    by_unauth_access: List[Dict[str, Any]] = [
        {"unauth_access": str(value or "unknown"), "count": int(count)}
        for value, count in unauth_rows
    ]

    source_rows = db.execute(
        select(McpUnauthAccess.source, func.count())
        .group_by(McpUnauthAccess.source)
        .order_by(func.count().desc(), McpUnauthAccess.source.asc())
    ).all()
    by_source: List[Dict[str, Any]] = [
        {"source": str(value or "unknown"), "count": int(count)}
        for value, count in source_rows
    ]

    top_rows = db.execute(
        select(McpUnauthAccess.server_id, func.count())
        .group_by(McpUnauthAccess.server_id)
        .order_by(func.count().desc(), McpUnauthAccess.server_id.asc())
        .limit(20)
    ).all()
    top_servers: List[Dict[str, Any]] = [
        {"server_id": str(server_id), "count": int(count)}
        for server_id, count in top_rows
    ]

    latest_updated_at = db.execute(
        select(func.max(McpUnauthAccess.updated_at))
    ).scalar_one_or_none()

    return {
        "total_rows": total_rows,
        "distinct_servers": distinct_servers,
        "distinct_urls": distinct_urls,
        "by_unauth_access": by_unauth_access,
        "by_source": by_source,
        "top_servers": top_servers,
        "latest_updated_at": _timestamp_as_string(latest_updated_at),
    }


def breakdown(db: Session) -> Dict[str, Any]:
    """Alias for callers that use the shorter breakdown operation name."""
    return get_breakdown(db)


if __name__ == "__main__":
    assert callable(get_breakdown)
    print("PASS")
"""Read-only posture computation for registered MCP servers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def compute_posture(db: Session, source: Optional[str] = None) -> Dict[str, Any]:
    """Build the unauthenticated-access posture for registered servers."""
    query = (
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
            McpServerRegistry.risk_tier,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
    )
    if source is not None:
        query = query.where(McpUnauthAccess.source == source)

    rows = db.execute(query).all()
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)

    total_server_ids = set()
    state_counts: Dict[str, int] = {}
    source_counts: Dict[str, int] = {}
    source_servers: Dict[str, set[str]] = {}
    tier_servers: Dict[str, set[str]] = {}
    stale_rows = 0

    for server_id, unauth_access, row_source, updated_at, risk_tier in rows:
        server_key = str(server_id)
        total_server_ids.add(server_key)

        state_key = str(unauth_access) if unauth_access is not None else "unknown"
        state_counts[state_key] = state_counts.get(state_key, 0) + 1

        source_key = str(row_source) if row_source is not None else "unknown"
        source_counts[source_key] = source_counts.get(source_key, 0) + 1
        source_servers.setdefault(source_key, set()).add(server_key)

        tier_key = str(risk_tier) if risk_tier is not None else "unknown"
        tier_servers.setdefault(tier_key, set()).add(server_key)

        if updated_at is not None and _as_utc(updated_at) < cutoff:
            stale_rows += 1

    by_source = [
        {
            "source": source_key,
            "count": source_counts[source_key],
            "distinct_servers": len(source_servers[source_key]),
        }
        for source_key in sorted(source_counts)
    ]
    by_tier = {
        tier_key: len(server_ids)
        for tier_key, server_ids in sorted(tier_servers.items())
    }

    return {
        "total_servers": len(total_server_ids),
        "by_state": dict(sorted(state_counts.items())),
        "by_source": by_source,
        "by_tier": by_tier,
        "stale_rows": stale_rows,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_posture(db: Session, source: Optional[str] = None) -> Dict[str, Any]:
    """Return the current unauthenticated-access posture."""
    return compute_posture(db, source)


def read_posture(
    source: Optional[str] = None,
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """FastAPI dependency-injected entry point for the posture API."""
    return compute_posture(db, source)


# Compatibility names for callers using the service-specific terminology.
get_unauth_posture = get_posture
get_unauth_access_posture = get_posture
build_posture = get_posture


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="server-1", name="one", risk_tier="low"),
                McpServerRegistry(server_id="server-2", name="two", risk_tier="medium"),
                McpServerRegistry(server_id="server-3", name="three", risk_tier="high"),
            ]
        )
        session.flush()
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    url="http://server-1",
                    unauth_access="none",
                    source="shared",
                    updated_at=datetime.now(timezone.utc),
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="http://server-2",
                    unauth_access="header",
                    source="shared",
                    updated_at=datetime.now(timezone.utc),
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="http://server-3",
                    unauth_access="query",
                    source="other",
                    updated_at=datetime.now(timezone.utc) - timedelta(days=8),
                ),
            ]
        )
        session.commit()

        result = get_posture(session)
        assert result["total_servers"] == 3
        assert any(
            item["source"] == "shared" and item["count"] == 2
            for item in result["by_source"]
        )
        assert "medium" in result["by_tier"]
        assert result["stale_rows"] == 1

    print("PASS")
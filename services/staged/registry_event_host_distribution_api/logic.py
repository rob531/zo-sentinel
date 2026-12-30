"""logic.py -- read-only host distribution computation for registry events."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def top_hosts(db: Session, days: int = 30, limit: int = 25) -> List[Dict[str, object]]:
    """Return the most active remote hosts in the recent registry-event window."""
    days = min(max(int(days), 1), 365)
    limit = min(max(int(limit), 1), 200)

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    host = func.coalesce(
        func.nullif(McpRegistryEvent.remote_host, ""),
        "unknown",
    )

    rows = db.execute(
        select(
            host.label("remote_host"),
            func.count().label("events"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label(
                "distinct_servers"
            ),
        )
        .where(
            McpRegistryEvent.observed_at >= cutoff,
            McpRegistryEvent.observed_at <= now,
        )
        .group_by(host)
    ).all()

    hosts = [
        {
            "remote_host": str(remote_host),
            "events": int(events),
            "distinct_servers": int(distinct_servers),
        }
        for remote_host, events, distinct_servers in rows
    ]
    hosts.sort(key=lambda item: (-item["events"], item["remote_host"]))
    return hosts[:limit]


def get_top_hosts(db: Session, days: int = 30, limit: int = 25) -> List[Dict[str, object]]:
    """Compatibility alias for callers using the query-oriented function name."""
    return top_hosts(db, days=days, limit=limit)


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    def override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_get_session

    observed_at = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        db.add_all(
            [
                McpRegistryEvent(
                    registry_name="registry-a",
                    version="1",
                    server_id="server-1",
                    remote_host="github.com",
                    observed_at=observed_at,
                ),
                McpRegistryEvent(
                    registry_name="registry-b",
                    version="1",
                    server_id="server-2",
                    remote_host="github.com",
                    observed_at=observed_at,
                ),
                McpRegistryEvent(
                    registry_name="registry-c",
                    version="1",
                    server_id="server-3",
                    remote_host="example.org",
                    observed_at=observed_at,
                ),
                McpRegistryEvent(
                    registry_name="registry-d",
                    version="1",
                    server_id="server-4",
                    remote_host="",
                    observed_at=observed_at,
                ),
            ]
        )
        db.commit()

        result = top_hosts(db)
        assert result[0]["remote_host"] == "github.com"
        assert result[0]["events"] == 2
        assert any(item["remote_host"] == "unknown" for item in result)
    finally:
        db.close()

    print("PASS")
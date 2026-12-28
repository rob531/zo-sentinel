"""logic.py -- the service's data/computation layer (one concern, one file).

Profiles tool-listing snapshots by discovery source using the real application
models and session dependency.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def profile_tool_snapshot_sources(
    source: str | None = None,
    days: int = 30,
    db: Session | None = None,
) -> dict:
    """Return source-level counts for tool-listing snapshots.

    Results are restricted to snapshots observed during the requested number
    of days and, when supplied, to one discovery source.
    """
    owns_session = db is None
    if db is None:
        db = next(get_session())

    try:
        cutoff = datetime.utcnow() - timedelta(days=max(0, int(days)))
        statement = select(
            McpToolListSnapshot.source,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.observed_at,
        ).where(McpToolListSnapshot.observed_at >= cutoff)

        if source is not None:
            statement = statement.where(McpToolListSnapshot.source == source)

        rows = db.execute(statement).all()

        total_snapshots = len(rows)
        all_tools: set[str] = set()
        all_servers: set[str] = set()
        grouped: dict[str, dict[str, Any]] = {}

        for row_source, server_id, tool_name, observed_at in rows:
            bucket_name = row_source if row_source is not None else "unknown"
            all_tools.add(tool_name)
            all_servers.add(server_id)

            bucket = grouped.setdefault(
                bucket_name,
                {
                    "source": bucket_name,
                    "snapshot_count": 0,
                    "tools": set(),
                    "servers": set(),
                    "last_observed": None,
                },
            )
            bucket["snapshot_count"] += 1
            bucket["tools"].add(tool_name)
            bucket["servers"].add(server_id)
            if observed_at is not None and (
                bucket["last_observed"] is None
                or observed_at > bucket["last_observed"]
            ):
                bucket["last_observed"] = observed_at

        by_source = []
        for bucket in grouped.values():
            last_observed = bucket["last_observed"]
            by_source.append(
                {
                    "source": bucket["source"],
                    "snapshot_count": bucket["snapshot_count"],
                    "tool_count": len(bucket["tools"]),
                    "server_count": len(bucket["servers"]),
                    "last_observed": (
                        last_observed.isoformat() if last_observed is not None else ""
                    ),
                }
            )

        by_source.sort(key=lambda item: (-item["snapshot_count"], item["source"]))

        return {
            "total_snapshots": total_snapshots,
            "distinct_tools": len(all_tools),
            "distinct_servers": len(all_servers),
            "by_source": by_source,
        }
    finally:
        if owns_session:
            db.close()


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()

    @test_app.get("/api/tool-snapshots/source-profile")
    def source_profile(
        source: str | None = None,
        days: int = 30,
        session: Session = Depends(get_session),
    ):
        return profile_tool_snapshot_sources(
            source=source,
            days=days,
            db=session,
        )

    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        now = datetime.utcnow()
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    read_date=now,
                    server_id="server-a",
                    source="alpha",
                    tool_name="tool-one",
                    tool_sha256="hash-one",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=2,
                    read_date=now,
                    server_id="server-b",
                    source="alpha",
                    tool_name="tool-two",
                    tool_sha256="hash-two",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=3,
                    read_date=now,
                    server_id="server-a",
                    source="beta",
                    tool_name="tool-three",
                    tool_sha256="hash-three",
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/tool-snapshots/source-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_snapshots"] == 3
        assert payload["distinct_servers"] == 2
        alpha = next(item for item in payload["by_source"] if item["source"] == "alpha")
        assert alpha["snapshot_count"] == 2

    print("PASS")
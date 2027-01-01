"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real MCP tool-list snapshots through the application SQLAlchemy
session and computes hashes shared by multiple distinct MCP servers.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def compute_shadow_report(db: Session) -> Dict[str, Any]:
    """Return SHA shadow statistics for tool bodies observed on multiple servers."""
    rows = db.execute(
        select(
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.server_id,
        ).order_by(McpToolListSnapshot.id)
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for tool_sha256, tool_name, server_id in rows:
        if not tool_sha256:
            continue

        sha = str(tool_sha256)
        group = grouped.setdefault(
            sha,
            {
                "tool_sha256": sha,
                "tool_name": str(tool_name or ""),
                "server_ids": set(),
                "occurrences": 0,
            },
        )
        if server_id is not None:
            group["server_ids"].add(str(server_id))
        group["occurrences"] += 1
        if not group["tool_name"] and tool_name:
            group["tool_name"] = str(tool_name)

    shadowed = [
        {
            "tool_sha256": group["tool_sha256"],
            "tool_name": group["tool_name"],
            "server_ids": sorted(group["server_ids"]),
            "occurrences": int(group["occurrences"]),
        }
        for group in grouped.values()
        if len(group["server_ids"]) >= 2
    ]
    shadowed.sort(
        key=lambda group: (
            -len(group["server_ids"]),
            -group["occurrences"],
            group["tool_sha256"],
        )
    )

    return {
        "total_sha": len(grouped),
        "shadowed_sha": len(shadowed),
        "groups": shadowed[:200],
    }


# Compatibility names for callers that use the service-specific naming.
get_shadow_report = compute_shadow_report
compute_sha_shadow = compute_shadow_report
get_sha_shadow = compute_shadow_report
get_sha_shadow_data = compute_shadow_report


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = session_factory()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                read_date=date(2024, 1, 1),
                server_id="s1",
                source="contract",
                tool_name="search",
                tool_sha256="t1",
                observed_at=datetime(2024, 1, 1, 12, 0, 0),
            ),
            McpToolListSnapshot(
                id=2,
                read_date=date(2024, 1, 2),
                server_id="s2",
                source="contract",
                tool_name="search",
                tool_sha256="t1",
                observed_at=datetime(2024, 1, 2, 12, 0, 0),
            ),
            McpToolListSnapshot(
                id=3,
                read_date=date(2024, 1, 3),
                server_id="s1",
                source="contract",
                tool_name="lookup",
                tool_sha256="t2",
                observed_at=datetime(2024, 1, 3, 12, 0, 0),
            ),
        ]
    )
    session.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = lambda: session

    @that_app.get("/api/tools/sha-shadow")
    def sha_shadow_endpoint(db: Session = Depends(get_session)):
        return compute_shadow_report(db)

    with TestClient(that_app) as client:
        response = client.get("/api/tools/sha-shadow")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_sha"] == 2
        assert payload["shadowed_sha"] == 1
        assert len(payload["groups"]) == 1
        group = payload["groups"][0]
        assert group["tool_sha256"] == "t1"
        assert set(group["server_ids"]) == {"s1", "s2"}
        assert group["occurrences"] == 2

    session.close()
    engine.dispose()
    print("PASS")
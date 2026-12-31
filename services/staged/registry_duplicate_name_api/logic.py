"""Data and computation for duplicate server-name clusters."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _url_host(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.hostname:
            return parsed.hostname
        return urlsplit(f"//{url}").hostname
    except ValueError:
        return None


def compute_duplicate_name_clusters(db: Session, limit: int = 20) -> Dict[str, Any]:
    """Find registry names shared by at least two distinct servers."""
    top_n = max(1, min(int(limit), 200))
    normalized_name = func.lower(McpServerRegistry.name)

    summary_rows = db.execute(
        select(
            normalized_name.label("normalized_name"),
            func.count(func.distinct(McpServerRegistry.server_id)).label("member_count"),
        )
        .where(McpServerRegistry.name.is_not(None))
        .group_by(normalized_name)
        .having(func.count(func.distinct(McpServerRegistry.server_id)) >= 2)
    ).all()

    if not summary_rows:
        return {"cluster_count": 0, "servers_involved": 0, "clusters": []}

    summaries = {
        str(row.normalized_name): int(row.member_count)
        for row in summary_rows
    }
    member_rows = db.execute(
        select(
            normalized_name.label("normalized_name"),
            McpServerRegistry.server_id,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            McpServerRegistry.url,
            McpServerRegistry.last_seen,
        )
        .where(normalized_name.in_(list(summaries)))
        .order_by(normalized_name, McpServerRegistry.server_id)
    ).all()

    members_by_name: Dict[str, List[Dict[str, Any]]] = {}
    seen_servers: Dict[str, set[str]] = {}
    for row in member_rows:
        name = str(row.normalized_name)
        server_id = str(row.server_id)
        if server_id in seen_servers.setdefault(name, set()):
            continue
        seen_servers[name].add(server_id)
        members_by_name.setdefault(name, []).append(
            {
                "server_id": server_id,
                "registry_source": row.registry_source,
                "risk_tier": row.risk_tier,
                "url_host": _url_host(row.url),
                "last_seen": row.last_seen,
            }
        )

    clusters: List[Dict[str, Any]] = []
    involved_servers: set[str] = set()
    for name, summary_count in summaries.items():
        members = members_by_name.get(name, [])
        if not members:
            continue
        server_ids = {member["server_id"] for member in members}
        involved_servers.update(server_ids)
        sources = sorted(
            {
                member["registry_source"]
                for member in members
                if member["registry_source"] is not None
            }
        )
        last_seen_values = [
            member["last_seen"]
            for member in members
            if member["last_seen"] is not None
        ]
        clusters.append(
            {
                "name": name,
                "member_count": len(server_ids),
                "registry_source_count": len(sources),
                "registry_sources": sources,
                "members": members,
                "last_seen_min": min(last_seen_values) if last_seen_values else None,
                "last_seen_max": max(last_seen_values) if last_seen_values else None,
            }
        )

    clusters.sort(key=lambda cluster: (-cluster["member_count"], cluster["name"]))
    return {
        "cluster_count": len(clusters),
        "servers_involved": len(involved_servers),
        "clusters": clusters[:top_n],
    }


def duplicate_name_clusters(db: Session, limit: int = 20) -> Dict[str, Any]:
    """Compatibility entry point for the duplicate-name service."""
    return compute_duplicate_name_clusters(db, limit)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/duplicate-name")
    def duplicate_name_endpoint(
        session: Session = Depends(get_session), limit: int = 20
    ) -> Dict[str, Any]:
        return compute_duplicate_name_clusters(session, limit)

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Acme MCP",
                    registry_source="registry-a",
                    url="https://one.example.com/mcp",
                    risk_tier="medium",
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="acme mcp",
                    registry_source="registry-b",
                    url="https://two.example.org/mcp",
                    risk_tier="high",
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Beta MCP",
                    registry_source="registry-a",
                    url="https://beta.example.com/mcp",
                    risk_tier="low",
                    last_seen=now,
                ),
                McpServerRegistry(
                    server_id="server-4",
                    name="Gamma MCP",
                    registry_source="registry-b",
                    url="https://gamma.example.com/mcp",
                    risk_tier="low",
                    last_seen=now,
                ),
            ]
        )
        session.commit()
        result = duplicate_name_endpoint(session=session)
        assert result["cluster_count"] == 1
        assert result["servers_involved"] == 2
        assert result["clusters"][0]["name"] == "acme mcp"
        assert result["clusters"][0]["member_count"] == 2

    print("PASS")
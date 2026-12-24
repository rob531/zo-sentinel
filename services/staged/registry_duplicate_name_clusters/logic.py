"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real server registry through the app SQLAlchemy session and computes
clusters of servers sharing the same normalized name.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def duplicate_name_clusters(db: Session) -> Dict[str, Any]:
    """Return duplicate-name clusters from the real registry."""
    total_registry_rows = int(
        db.execute(
            select(func.count()).select_from(McpServerRegistry)
        ).scalar_one()
    )

    name_key = func.lower(func.trim(McpServerRegistry.name)).label("name_key")
    server_count = func.count(func.distinct(McpServerRegistry.server_id))
    duplicate_keys = (
        select(name_key, server_count.label("cluster_size"))
        .where(McpServerRegistry.name.is_not(None))
        .group_by(name_key)
        .having(server_count >= 2)
        .subquery()
    )

    rows = db.execute(
        select(
            duplicate_keys.c.name_key,
            McpServerRegistry.server_id,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
        )
        .join(
            duplicate_keys,
            duplicate_keys.c.name_key == name_key,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for key, server_id, registry_source, risk_tier in rows:
        cluster = grouped.setdefault(
            str(key),
            {
                "server_ids": set(),
                "registry_sources": set(),
                "risk_tiers": set(),
            },
        )
        if server_id is not None:
            cluster["server_ids"].add(str(server_id))
        if registry_source is not None:
            cluster["registry_sources"].add(str(registry_source))
        if risk_tier is not None:
            cluster["risk_tiers"].add(str(risk_tier))

    clusters = []
    affected_server_ids = set()
    for key in sorted(grouped):
        cluster = grouped[key]
        server_ids = sorted(cluster["server_ids"])
        registry_sources = sorted(cluster["registry_sources"])
        risk_tiers = sorted(cluster["risk_tiers"])
        affected_server_ids.update(server_ids)
        clusters.append(
            {
                "name_key": key,
                "cluster_size": len(server_ids),
                "server_ids": server_ids,
                "registry_sources": registry_sources,
                "risk_tiers": risk_tiers,
                "spans_multiple_tiers": len(risk_tiers) > 1,
            }
        )

    largest_cluster_size = max(
        (cluster["cluster_size"] for cluster in clusters),
        default=0,
    )
    return {
        "total_registry_rows": total_registry_rows,
        "duplicate_clusters": clusters,
        "affected_servers": len(affected_server_ids),
        "largest_cluster_size": largest_cluster_size,
    }


compute_duplicate_name_clusters = duplicate_name_clusters


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/test")
    def test_endpoint(session: Session = __import__("fastapi").Depends(get_session)):
        return duplicate_name_clusters(session)

    seed_session = TestingSession()
    seed_session.add_all(
        [
            McpServerRegistry(
                server_id="server-1",
                name="Acme Tool",
                registry_source="registry-a",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="server-2",
                name=" acme tool ",
                registry_source="registry-b",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="server-3",
                name="Unique One",
                registry_source="registry-a",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="server-4",
                name="Unique Two",
                registry_source="registry-a",
                risk_tier="low",
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    response = TestClient(that_app).get("/test")
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["duplicate_clusters"]) == 1
    assert payload["duplicate_clusters"][0]["cluster_size"] == 2
    assert payload["affected_servers"] == 2
    assert payload["largest_cluster_size"] == 2
    print("PASS")
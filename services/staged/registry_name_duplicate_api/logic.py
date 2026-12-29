"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real registry through the application's SQLAlchemy session and
reports display names shared by multiple registry servers.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def find_duplicate_names(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Return duplicate display-name groups and their registry totals.

    Names are compared case-insensitively. Totals describe all duplicate
    groups, while the returned group list is limited and ordered by group
    size descending and normalized name ascending.
    """
    group_rows = db.execute(
        select(
            func.lower(McpServerRegistry.name),
            func.count(func.distinct(McpServerRegistry.server_id)),
        )
        .where(McpServerRegistry.name.is_not(None))
        .group_by(func.lower(McpServerRegistry.name))
        .having(func.count(func.distinct(McpServerRegistry.server_id)) > 1)
    ).all()

    duplicate_groups = len(group_rows)
    rows_involved = sum(int(count) for _, count in group_rows)
    groups: List[Dict[str, Any]] = []

    for normalized_name, group_size in group_rows:
        registry_rows = db.execute(
            select(
                McpServerRegistry.server_id,
                McpServerRegistry.registry_source,
                McpServerRegistry.risk_tier,
            ).where(func.lower(McpServerRegistry.name) == normalized_name)
        ).all()

        server_ids = sorted(
            {str(server_id) for server_id, _, _ in registry_rows if server_id is not None}
        )
        registry_sources = sorted(
            {
                str(registry_source) if registry_source is not None else "unknown"
                for _, registry_source, _ in registry_rows
            }
        )
        risk_tiers = sorted(
            {
                str(risk_tier) if risk_tier is not None else "unknown"
                for _, _, risk_tier in registry_rows
            }
        )

        groups.append(
            {
                "name": str(normalized_name),
                "server_ids": server_ids,
                "registry_sources": registry_sources,
                "risk_tiers": risk_tiers,
                "group_size": int(group_size),
            }
        )

    groups.sort(key=lambda group: (-group["group_size"], group["name"]))
    capped_limit = max(0, int(limit))
    groups = groups[:capped_limit]

    for group in groups:
        group.pop("group_size", None)

    return {
        "duplicate_groups": duplicate_groups,
        "rows_involved": rows_involved,
        "groups": groups,
    }


# Keep the small set of conventional names available to thin routers.
get_duplicate_names = find_duplicate_names
get_name_duplicates = find_duplicate_names
duplicate_name_report = find_duplicate_names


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
    McpServerRegistry.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, autoflush=False)

    with test_session_factory() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-a",
                    name="Acme Tool",
                    registry_source="source-a",
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="server-b",
                    name="acme tool",
                    registry_source="source-b",
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="server-c",
                    name="Unique Tool",
                    registry_source="source-c",
                    risk_tier="low",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with test_session_factory() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/name-duplicates")
    def registry_name_duplicates(
        limit: int = 50,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return find_duplicate_names(db, limit=limit)

    response = TestClient(that_app).get("/api/registry/name-duplicates")
    payload = response.json()
    assert response.status_code == 200
    assert payload["duplicate_groups"] == 1
    assert payload["rows_involved"] == 2
    assert len(payload["groups"]) == 1
    assert len(payload["groups"][0]["server_ids"]) == 2
    assert len(payload["groups"][0]["risk_tiers"]) == 2
    print("PASS")
"""logic.py -- alias-cluster computation over the real application data layer.

Groups server identities by their canonical server identity and exposes the
distinct server IDs that collapse onto each canonical identity. The module
uses the application's SQLAlchemy session and models directly; no local or
stub data layer is used by the service.
"""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


router = APIRouter()


def get_alias_clusters(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Return canonical server identities having at least two distinct aliases.

    The initial query performs the alias count and grouping in SQL. The
    selected canonical IDs are then expanded to provide their members and
    identity keys.
    """
    if limit <= 0:
        return {"clusters": [], "cluster_count": 0, "total_aliases": 0}

    grouped_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            func.count(func.distinct(ServerIdentity.server_id)).label("alias_count"),
            func.max(ServerIdentity.identity_class).label("identity_class"),
            func.max(ServerIdentity.rule).label("rule"),
        )
        .group_by(ServerIdentity.canonical_server_id)
        .having(func.count(func.distinct(ServerIdentity.server_id)) >= 2)
        .order_by(
            func.count(func.distinct(ServerIdentity.server_id)).desc(),
            ServerIdentity.canonical_server_id.asc(),
        )
        .limit(limit)
    ).all()

    if not grouped_rows:
        return {"clusters": [], "cluster_count": 0, "total_aliases": 0}

    canonical_ids = [row.canonical_server_id for row in grouped_rows]
    detail_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            ServerIdentity.server_id,
            ServerIdentity.identity_class,
            ServerIdentity.identity_key,
            ServerIdentity.rule,
        ).where(ServerIdentity.canonical_server_id.in_(canonical_ids))
    ).all()

    details: Dict[str, Dict[str, Any]] = {}
    for row in detail_rows:
        cluster = details.setdefault(
            row.canonical_server_id,
            {"members": set(), "identity_keys": set()},
        )
        cluster["members"].add(row.server_id)
        cluster["identity_keys"].add(row.identity_key)

    clusters: List[Dict[str, Any]] = []
    total_aliases = 0
    for row in grouped_rows:
        detail = details.get(
            row.canonical_server_id,
            {"members": set(), "identity_keys": set()},
        )
        alias_count = int(row.alias_count)
        total_aliases += alias_count
        clusters.append(
            {
                "canonical_server_id": row.canonical_server_id,
                "alias_count": alias_count,
                "identity_class": row.identity_class,
                "identity_keys": sorted(detail["identity_keys"]),
                "rule": row.rule,
                "members": sorted(detail["members"]),
            }
        )

    return {
        "clusters": clusters,
        "cluster_count": len(clusters),
        "total_aliases": total_aliases,
    }


@router.get("/identity/alias-clusters")
def read_alias_clusters(
    limit: int = Query(default=50, ge=1),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Expose canonical server identity alias clusters."""
    return get_alias_clusters(db, limit)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")
    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="base-a",
                    identity_key="identity-a",
                    identity_class="host",
                    canonical_server_id="canon-1",
                    rule="alias",
                ),
                ServerIdentity(
                    server_id="server-b",
                    base_key="base-b",
                    identity_key="identity-b",
                    identity_class="host",
                    canonical_server_id="canon-1",
                    rule="alias",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="base-c",
                    identity_key="identity-c",
                    identity_class="host",
                    canonical_server_id="canon-1",
                    rule="alias",
                ),
                ServerIdentity(
                    server_id="server-unique",
                    base_key="base-unique",
                    identity_key="identity-unique",
                    identity_class="host",
                    canonical_server_id="canon-2",
                    rule="alias",
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/identity/alias-clusters?limit=10")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["clusters"]) == 1
    cluster = payload["clusters"][0]
    assert cluster["alias_count"] == 3
    assert set(cluster["members"]) == {"server-a", "server-b", "server-c"}
    assert payload["cluster_count"] == 1
    assert payload["total_aliases"] == 3
    print("PASS")
"""Logic for identity cluster multiplicity over the real server identity data."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ServerIdentity


def get_cluster_multiplicity(db: Session) -> Dict[str, Any]:
    """Return identity-family counts and their canonical server identifiers."""
    count_rows = db.execute(
        select(
            ServerIdentity.identity_key,
            func.count(ServerIdentity.server_id),
        )
        .group_by(ServerIdentity.identity_key)
    ).all()

    canonical_rows = db.execute(
        select(
            ServerIdentity.identity_key,
            ServerIdentity.canonical_server_id,
            func.max(ServerIdentity.identity_class),
        )
        .group_by(
            ServerIdentity.identity_key,
            ServerIdentity.canonical_server_id,
        )
    ).all()

    canonical_by_identity: Dict[str, list[str]] = {}
    identity_classes: Dict[str, str] = {}
    for identity_key, canonical_server_id, identity_class in canonical_rows:
        canonical_by_identity.setdefault(identity_key, []).append(canonical_server_id)
        identity_classes[identity_key] = identity_class or "unknown"

    clusters = []
    total_servers = 0
    max_cluster_size = 0
    for identity_key, server_count in count_rows:
        server_count = int(server_count)
        total_servers += server_count
        max_cluster_size = max(max_cluster_size, server_count)
        if server_count > 1:
            clusters.append(
                {
                    "identity_key": identity_key,
                    "identity_class": identity_classes.get(identity_key, "unknown"),
                    "server_count": server_count,
                    "canonical_server_ids": sorted(
                        canonical_by_identity.get(identity_key, [])
                    ),
                }
            )

    clusters.sort(key=lambda cluster: (-cluster["server_count"], cluster["identity_key"]))
    return {
        "clusters": clusters,
        "total_clusters": len(count_rows),
        "total_servers": total_servers,
        "max_cluster_size": max_cluster_size,
    }


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    ServerIdentity.metadata.create_all(engine)

    with testing_session() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="base-a",
                    identity_key="fs_a",
                    identity_class="filesystem",
                    canonical_server_id="canonical-a",
                    rule="same-identity",
                ),
                ServerIdentity(
                    server_id="server-b",
                    base_key="base-b",
                    identity_key="fs_a",
                    identity_class="filesystem",
                    canonical_server_id="canonical-b",
                    rule="same-identity",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="base-c",
                    identity_key="fs_b",
                    identity_class="filesystem",
                    canonical_server_id="canonical-c",
                    rule="same-identity",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with testing_session() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/identity/cluster-multiplicity")
    def cluster_multiplicity(db: Session = Depends(get_session)):
        return get_cluster_multiplicity(db)

    with TestClient(test_app) as client:
        response = client.get("/api/identity/cluster-multiplicity")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 3
        assert payload["total_clusters"] == 2
        fs_a = next(
            cluster
            for cluster in payload["clusters"]
            if cluster["identity_key"] == "fs_a"
        )
        assert fs_a["server_count"] == 2
        assert all(cluster["server_count"] > 1 for cluster in payload["clusters"])

    print("PASS")


if __name__ == "__main__":
    _self_test()
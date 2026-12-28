"""Logic for identity-key collision and orphan-canonical reporting."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def identity_collision_report(db: Session) -> Dict[str, Any]:
    """Build the identity collision and orphan-canonical reports."""
    total_rows = int(
        db.execute(select(func.count()).select_from(ServerIdentity)).scalar_one()
    )
    distinct_identity_keys = int(
        db.execute(
            select(func.count(func.distinct(ServerIdentity.identity_key)))
        ).scalar_one()
    )
    distinct_server_ids = int(
        db.execute(
            select(func.count(func.distinct(ServerIdentity.server_id)))
        ).scalar_one()
    )

    collision_count = int(
        db.execute(
            select(func.count()).select_from(
                select(ServerIdentity.identity_key)
                .group_by(ServerIdentity.identity_key)
                .having(
                    func.count(func.distinct(ServerIdentity.server_id)) > 1
                )
                .subquery()
            )
        ).scalar_one()
    )

    collision_rows = db.execute(
        select(
            ServerIdentity.identity_key,
            func.count(func.distinct(ServerIdentity.server_id)).label("server_count"),
            func.min(ServerIdentity.identity_class).label("identity_class"),
            func.min(ServerIdentity.rule).label("rule"),
        )
        .group_by(ServerIdentity.identity_key)
        .having(func.count(func.distinct(ServerIdentity.server_id)) > 1)
        .order_by(
            func.count(func.distinct(ServerIdentity.server_id)).desc(),
            ServerIdentity.identity_key,
        )
        .limit(200)
    ).all()

    collision_keys = [row.identity_key for row in collision_rows]
    member_rows = db.execute(
        select(ServerIdentity.identity_key, ServerIdentity.server_id).where(
            ServerIdentity.identity_key.in_(collision_keys)
        )
    ).all()

    server_ids_by_key: Dict[str, set[str]] = {}
    for identity_key, server_id in member_rows:
        server_ids_by_key.setdefault(identity_key, set()).add(server_id)

    collisions = [
        {
            "identity_key": row.identity_key,
            "server_ids": sorted(server_ids_by_key.get(row.identity_key, set())),
            "server_count": int(row.server_count),
            "identity_class": row.identity_class,
            "rule": row.rule,
        }
        for row in collision_rows
    ]

    server_ids = select(ServerIdentity.server_id)
    orphan_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            func.count(func.distinct(ServerIdentity.server_id)).label("member_count"),
            func.min(ServerIdentity.identity_class).label("identity_class"),
        )
        .where(ServerIdentity.canonical_server_id.notin_(server_ids))
        .group_by(ServerIdentity.canonical_server_id)
        .order_by(ServerIdentity.canonical_server_id)
    ).all()

    orphan_canonicals = [
        {
            "canonical_server_id": row.canonical_server_id,
            "member_count": int(row.member_count),
            "identity_class": row.identity_class,
        }
        for row in orphan_rows
    ]

    return {
        "total_rows": total_rows,
        "distinct_identity_keys": distinct_identity_keys,
        "distinct_server_ids": distinct_server_ids,
        "collision_count": collision_count,
        "orphan_canonical_count": len(orphan_canonicals),
        "collisions": collisions,
        "orphan_canonicals": orphan_canonicals,
    }


get_identity_collision_report = identity_collision_report
get_collision_report = identity_collision_report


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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestSession()
    ServerIdentity.__table__.create(bind=test_engine)

    test_db.add_all(
        [
            ServerIdentity(
                server_id="server-a",
                base_key="base-a",
                identity_key="shared-key",
                identity_class="host",
                canonical_server_id="missing-canonical",
                rule="normalize-host",
            ),
            ServerIdentity(
                server_id="server-b",
                base_key="base-b",
                identity_key="shared-key",
                identity_class="host",
                canonical_server_id="missing-canonical",
                rule="normalize-host",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/identity/collisions")
    def test_identity_collisions(db: Session = Depends(get_session)):
        return identity_collision_report(db)

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/identity/collisions")
        assert response.status_code == 200
        payload = response.json()
        assert payload["collision_count"] == 1
        assert len(payload["collisions"]) == 1
        assert len(payload["collisions"][0]["server_ids"]) == 2
        assert payload["orphan_canonical_count"] == 1

    print("PASS")
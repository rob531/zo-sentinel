"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def canonical_map(db: Session) -> Dict[str, object]:
    """Build the canonical server identity map from the real identity table."""
    total = int(
        db.execute(
            select(func.count()).select_from(ServerIdentity)
        ).scalar_one()
    )

    class_rows = db.execute(
        select(
            ServerIdentity.identity_class,
            func.count().label("member_count"),
            func.count(
                func.distinct(ServerIdentity.canonical_server_id)
            ).label("distinct_canonical"),
        )
        .group_by(ServerIdentity.identity_class)
        .order_by(
            func.count().desc(),
            ServerIdentity.identity_class.asc(),
        )
    ).all()

    classes: List[Dict[str, object]] = [
        {
            "identity_class": identity_class,
            "member_count": int(member_count),
            "distinct_canonical": int(distinct_canonical),
        }
        for identity_class, member_count, distinct_canonical in class_rows
    ]

    cluster_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            func.count().label("member_count"),
        )
        .group_by(ServerIdentity.canonical_server_id)
        .order_by(
            func.count().desc(),
            ServerIdentity.canonical_server_id.asc(),
        )
        .limit(50)
    ).all()

    canonical_clusters: List[Dict[str, object]] = [
        {
            "canonical_server_id": canonical_server_id,
            "member_count": int(member_count),
        }
        for canonical_server_id, member_count in cluster_rows
    ]

    return {
        "total": total,
        "classes": classes,
        "canonical_clusters": canonical_clusters,
    }


def get_canonical_map(db: Session) -> Dict[str, object]:
    """Return the canonical server identity map."""
    return canonical_map(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine("sqlite://")
    ServerIdentity.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/server-identity/canonical-map")
    def canonical_map_route(db: Session = Depends(get_session)):
        return canonical_map(db)

    with TestSession() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="alpha",
                    canonical_server_id="canonical-1",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="base-2",
                    identity_key="identity-2",
                    identity_class="beta",
                    canonical_server_id="canonical-1",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="base-3",
                    identity_key="identity-3",
                    identity_class="alpha",
                    canonical_server_id="canonical-2",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="server-4",
                    base_key="base-4",
                    identity_key="identity-4",
                    identity_class="beta",
                    canonical_server_id="canonical-2",
                    rule="test-rule",
                ),
            ]
        )
        db.commit()

        result = canonical_map(db)
        assert result["total"] == 4
        assert result["classes"]
        assert len(result["classes"]) == 2
        assert result["canonical_clusters"][0]["member_count"] == 2

    print("PASS")
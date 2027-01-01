"""logic.py -- server identity base-key fanout computation."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.models import ServerIdentity


def base_key_fanout(db: Session, min_group: int = 2) -> Dict[str, Any]:
    """Return server identities grouped by base key.

    Only base keys represented by at least ``min_group`` distinct servers are
    returned. The default threshold of two keeps the result to fanout groups.
    """
    threshold = max(2, int(min_group))

    grouped_rows = db.execute(
        select(
            ServerIdentity.base_key,
            func.min(ServerIdentity.identity_class).label("identity_class"),
            func.min(ServerIdentity.canonical_server_id).label(
                "canonical_server_id"
            ),
            func.count(distinct(ServerIdentity.server_id)).label("member_count"),
        )
        .group_by(ServerIdentity.base_key)
        .having(func.count(distinct(ServerIdentity.server_id)) >= threshold)
        .order_by(ServerIdentity.base_key)
    ).all()

    groups = []
    all_server_ids = set()

    for base_key, identity_class, canonical_server_id, member_count in grouped_rows:
        server_ids = [
            row[0]
            for row in db.execute(
                select(ServerIdentity.server_id)
                .where(ServerIdentity.base_key == base_key)
                .distinct()
                .order_by(ServerIdentity.server_id)
            ).all()
        ]

        groups.append(
            {
                "base_key": base_key,
                "identity_class": identity_class,
                "canonical_server_id": canonical_server_id,
                "server_ids": server_ids,
                "member_count": int(member_count),
            }
        )
        all_server_ids.update(server_ids)

    return {
        "min_group": threshold,
        "groups": groups,
        "total_groups": len(groups),
        "total_servers": len(all_server_ids),
    }


compute_base_key_fanout = base_key_fanout
get_base_key_fanout = base_key_fanout


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    test_db.add_all(
        [
            ServerIdentity(
                server_id="server-a",
                base_key="acme:*",
                identity_key="identity-a",
                identity_class="acme",
                canonical_server_id="canonical-a",
                rule="acme",
            ),
            ServerIdentity(
                server_id="server-b",
                base_key="acme:*",
                identity_key="identity-b",
                identity_class="acme",
                canonical_server_id="canonical-a",
                rule="acme",
            ),
            ServerIdentity(
                server_id="server-c",
                base_key="unique:a",
                identity_key="identity-c",
                identity_class="acme",
                canonical_server_id="canonical-c",
                rule="acme",
            ),
            ServerIdentity(
                server_id="server-d",
                base_key="unique:b",
                identity_key="identity-d",
                identity_class="acme",
                canonical_server_id="canonical-d",
                rule="acme",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/identity/base-key-fanout")
    def get_fanout(min_group: int = 2, db: Session = Depends(get_session)):
        return base_key_fanout(db, min_group=min_group)

    response = TestClient(test_app).get(
        "/api/identity/base-key-fanout", params={"min_group": 2}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_groups"] == 1
    assert payload["groups"][0]["member_count"] == 2
    assert len(payload["groups"][0]["server_ids"]) == 2
    assert payload["groups"][0]["server_ids"] == sorted(
        payload["groups"][0]["server_ids"]
    )
    print("PASS")
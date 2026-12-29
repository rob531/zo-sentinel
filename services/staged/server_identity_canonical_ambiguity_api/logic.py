"""logic.py -- server identity canonical ambiguity computation.

Reads the real ServerIdentity model through the application database session and
returns canonical server groupings containing more than one distinct server ID.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def canonical_ambiguity(db: Session) -> Dict[str, Any]:
    """Return canonical server groups containing multiple distinct server IDs."""
    grouped_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            func.count(func.distinct(ServerIdentity.server_id)).label("member_count"),
        )
        .where(ServerIdentity.canonical_server_id.is_not(None))
        .group_by(ServerIdentity.canonical_server_id)
        .having(func.count(func.distinct(ServerIdentity.server_id)) > 1)
    ).all()

    ambiguous_count = len(grouped_rows)
    if not grouped_rows:
        return {"ambiguous_count": 0, "groups": []}

    canonical_ids = [row.canonical_server_id for row in grouped_rows]
    member_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            ServerIdentity.server_id,
            ServerIdentity.identity_class,
            ServerIdentity.rule,
        )
        .where(ServerIdentity.canonical_server_id.in_(canonical_ids))
        .order_by(
            ServerIdentity.canonical_server_id,
            ServerIdentity.server_id,
        )
    ).all()

    members_by_canonical: Dict[Any, List[Any]] = {}
    classes_by_canonical: Dict[Any, set[str]] = {}
    rules_by_canonical: Dict[Any, List[str]] = {}

    for row in member_rows:
        canonical_id = row.canonical_server_id
        members_by_canonical.setdefault(canonical_id, []).append(row.server_id)
        classes_by_canonical.setdefault(canonical_id, set()).add(row.identity_class)
        rules_by_canonical.setdefault(canonical_id, []).append(row.rule)

    groups: List[Dict[str, Any]] = []
    for row in grouped_rows:
        canonical_id = row.canonical_server_id
        members = sorted(set(members_by_canonical.get(canonical_id, [])))
        identity_classes = sorted(
            value for value in classes_by_canonical.get(canonical_id, set()) if value is not None
        )
        rules = sorted(
            value for value in rules_by_canonical.get(canonical_id, []) if value is not None
        )
        groups.append(
            {
                "canonical_server_id": canonical_id,
                "member_count": int(row.member_count),
                "identity_classes": identity_classes,
                "rule": rules[0] if rules else None,
                "members": members,
            }
        )

    groups.sort(key=lambda group: (-group["member_count"], group["canonical_server_id"]))
    return {
        "ambiguous_count": ambiguous_count,
        "groups": groups[:200],
    }


def get_canonical_ambiguity(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the canonical ambiguity computation."""
    return canonical_ambiguity(db)


def canonical_ambiguity_report(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the canonical ambiguity computation."""
    return canonical_ambiguity(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="base-a",
                    identity_key="identity-a",
                    identity_class="registered",
                    canonical_server_id="canonical-a",
                    rule="exact-match",
                ),
                ServerIdentity(
                    server_id="server-b",
                    base_key="base-b",
                    identity_key="identity-b",
                    identity_class="alias",
                    canonical_server_id="canonical-a",
                    rule="exact-match",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="base-c",
                    identity_key="identity-c",
                    identity_class="registered",
                    canonical_server_id="canonical-b",
                    rule="exact-match",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/server-identity/canonical-ambiguity")
    def canonical_ambiguity_endpoint(session=Depends(get_session)):
        return canonical_ambiguity(session)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/server-identity/canonical-ambiguity")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ambiguous_count"] == 1
    assert len(payload["groups"]) == 1
    assert payload["groups"][0]["member_count"] == 2
    assert payload["groups"][0]["members"] == ["server-a", "server-b"]
    print("PASS")
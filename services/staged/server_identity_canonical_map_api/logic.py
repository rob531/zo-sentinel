"""Data and computation layer for the server identity canonical map."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def canonical_map(db: Session) -> Dict[str, Any]:
    """Build the alias-to-canonical map grouped by identity class."""
    rows = db.execute(
        select(
            ServerIdentity.server_id,
            ServerIdentity.canonical_server_id,
            ServerIdentity.base_key,
            ServerIdentity.identity_key,
            ServerIdentity.identity_class,
            ServerIdentity.rule,
            ServerIdentity.updated_at,
        )
    ).all()

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    canonical_ids = set()
    total_alias = 0

    for row in rows:
        identity_class = row.identity_class or "unknown"
        grouped.setdefault(identity_class, []).append(
            {
                "server_id": row.server_id,
                "canonical_server_id": row.canonical_server_id,
                "base_key": row.base_key,
                "identity_key": row.identity_key,
                "rule": row.rule,
                "updated_at": row.updated_at,
            }
        )
        canonical_ids.add(row.canonical_server_id)
        if row.server_id != row.canonical_server_id:
            total_alias += 1

    classes: List[Dict[str, Any]] = []
    for identity_class in sorted(grouped):
        members = sorted(
            grouped[identity_class], key=lambda member: member["server_id"]
        )
        classes.append(
            {
                "identity_class": identity_class,
                "canonical_count": len(
                    {
                        member["canonical_server_id"]
                        for member in members
                        if member["canonical_server_id"] is not None
                    }
                ),
                "alias_count": sum(
                    1
                    for member in members
                    if member["server_id"] != member["canonical_server_id"]
                ),
                "members": members,
            }
        )

    return {
        "classes": classes,
        "total_canonical": len(
            {canonical_id for canonical_id in canonical_ids if canonical_id is not None}
        ),
        "total_alias": total_alias,
    }


build_canonical_map = canonical_map


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    statements: List[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def record_writes(
        conn, cursor, statement, parameters, context, executemany
    ) -> None:
        operation = statement.lstrip().split(None, 1)[0].upper()
        if operation in {"INSERT", "UPDATE", "DELETE"}:
            statements.append(statement)

    db = Session(engine)
    db.add_all(
        [
            ServerIdentity(
                server_id="alias-a",
                base_key="host:alias-a",
                identity_key="alias-a",
                identity_class="shared",
                canonical_server_id="canonical-1",
                rule="shared-host",
            ),
            ServerIdentity(
                server_id="alias-b",
                base_key="host:alias-b",
                identity_key="alias-b",
                identity_class="shared",
                canonical_server_id="canonical-1",
                rule="shared-host",
            ),
            ServerIdentity(
                server_id="standalone-1",
                base_key="host:standalone-1",
                identity_key="standalone-1",
                identity_class="canonical",
                canonical_server_id="standalone-1",
                rule="standalone",
            ),
        ]
    )
    db.commit()
    statements.clear()

    test_app = FastAPI()

    @test_app.get("/api/identity/canonical-map")
    def read_canonical_map(session: Session = Depends(get_session)):
        return canonical_map(session)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/identity/canonical-map")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["classes"]) == 2
    by_class = {entry["identity_class"]: entry for entry in payload["classes"]}
    assert by_class["shared"]["alias_count"] == 2
    assert by_class["canonical"]["members"][0]["server_id"] == "standalone-1"
    assert payload["total_alias"] == 2
    assert not statements, statements

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()
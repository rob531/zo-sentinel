"""Data and computation for canonical server identity conflicts."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def canonical_conflicts(db: Session) -> Dict[str, Any]:
    """Return identity-merge groups from the real server_identity table."""
    rows = db.execute(
        select(
            ServerIdentity.server_id,
            ServerIdentity.canonical_server_id,
            ServerIdentity.identity_class,
            ServerIdentity.rule,
        ).where(ServerIdentity.canonical_server_id != ServerIdentity.server_id)
    ).all()

    groups: Dict[str, Dict[str, Any]] = {}
    for server_id, canonical_server_id, identity_class, rule in rows:
        canonical_id = str(canonical_server_id)
        group = groups.setdefault(
            canonical_id,
            {
                "canonical_server_id": canonical_id,
                "member_count": 0,
                "members": [],
                "identity_class": identity_class,
                "rule": rule,
            },
        )
        group["member_count"] += 1
        group["members"].append(str(server_id))

    output_rows: List[Dict[str, Any]] = []
    for group in groups.values():
        group["members"] = sorted(group["members"])
        output_rows.append(group)

    output_rows.sort(key=lambda row: (-row["member_count"], row["canonical_server_id"]))
    return {"merged_groups": len(output_rows), "rows": output_rows}


def get_canonical_conflicts(db: Session) -> Dict[str, Any]:
    """Alias for callers that use a getter-style computation name."""
    return canonical_conflicts(db)


def compute_canonical_conflicts(db: Session) -> Dict[str, Any]:
    """Alias for callers that use a compute-style computation name."""
    return canonical_conflicts(db)


def _self_test() -> None:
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
    session_factory = sessionmaker(bind=engine)

    session = session_factory()
    try:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="base-a",
                    identity_key="key-a",
                    identity_class="dns",
                    canonical_server_id="server-b",
                    rule="same-host",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="base-c",
                    identity_key="key-c",
                    identity_class="dns",
                    canonical_server_id="server-b",
                    rule="same-host",
                ),
                ServerIdentity(
                    server_id="singleton",
                    base_key="base-d",
                    identity_key="key-d",
                    identity_class="dns",
                    canonical_server_id="singleton",
                    rule="same-host",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/server-identity/canonical-conflicts")
    def canonical_conflicts_endpoint(db: Session = Depends(get_session)):
        return canonical_conflicts(db)

    response = TestClient(test_app).get("/api/server-identity/canonical-conflicts")
    assert response.status_code == 200
    payload = response.json()
    assert payload["merged_groups"] == 1
    assert payload["rows"][0]["member_count"] == 2
    assert "singleton" not in payload["rows"][0]["members"]
    print("PASS")


if __name__ == "__main__":
    _self_test()
"""logic.py -- server identity reassignment computation.

Reads the authoritative ServerIdentity records through the real application
session and summarizes records folded into a different canonical server.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def get_identity_reassignments(db: Session) -> Dict[str, Any]:
    """Return reassignment counts and samples grouped by identity class."""
    rows = db.execute(
        select(ServerIdentity)
        .where(
            ServerIdentity.canonical_server_id.is_distinct_from(
                ServerIdentity.server_id
            )
        )
        .order_by(ServerIdentity.identity_class, ServerIdentity.server_id)
    ).scalars().all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        identity_class = row.identity_class or "unknown"
        entry = grouped.setdefault(
            identity_class,
            {
                "identity_class": identity_class,
                "reassigned_count": 0,
                "sample_server_ids": [],
                "oldest_updated_at": None,
                "newest_updated_at": None,
            },
        )
        entry["reassigned_count"] += 1
        if len(entry["sample_server_ids"]) < 50:
            entry["sample_server_ids"].append(row.server_id)

        updated_at = row.updated_at
        if updated_at is not None:
            if entry["oldest_updated_at"] is None or updated_at < entry["oldest_updated_at"]:
                entry["oldest_updated_at"] = updated_at
            if entry["newest_updated_at"] is None or updated_at > entry["newest_updated_at"]:
                entry["newest_updated_at"] = updated_at

    return {
        "total_reassigned": len(rows),
        "by_identity_class": [grouped[key] for key in sorted(grouped)],
        "generated_at": datetime.now(timezone.utc),
    }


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
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            ServerIdentity(
                server_id="server-a",
                base_key="base-a",
                identity_key="identity-a",
                identity_class="mcp",
                canonical_server_id="canonical-1",
                rule="test",
            ),
            ServerIdentity(
                server_id="server-b",
                base_key="base-b",
                identity_key="identity-b",
                identity_class="mcp",
                canonical_server_id="canonical-1",
                rule="test",
            ),
            ServerIdentity(
                server_id="server-c",
                base_key="base-c",
                identity_key="identity-c",
                identity_class="web",
                canonical_server_id="server-c",
                rule="test",
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()

    @test_app.get("/api/identity/reassignments")
    def identity_reassignments(db: Session = Depends(get_session)):
        return get_identity_reassignments(db)

    def override_session():
        yield testing_session

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/api/identity/reassignments")
    payload = response.json()

    assert response.status_code == 200
    assert payload["total_reassigned"] == 2
    assert payload["by_identity_class"][0]["reassigned_count"] == 2
    print("PASS")
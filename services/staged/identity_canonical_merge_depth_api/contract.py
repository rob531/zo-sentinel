"""Acceptance self-test for the identity canonical merge depth service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, ServerIdentity

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            ServerIdentity(
                server_id="server-a",
                base_key="base-a",
                identity_key="identity-a",
                identity_class="MCP",
                canonical_server_id="canonical-group-1",
                rule="exact",
            ),
            ServerIdentity(
                server_id="server-b",
                base_key="base-b",
                identity_key="identity-b",
                identity_class="MCP",
                canonical_server_id="canonical-group-1",
                rule="exact",
            ),
            ServerIdentity(
                server_id="server-c",
                base_key="base-c",
                identity_key="identity-c",
                identity_class="MCP",
                canonical_server_id="canonical-group-1",
                rule="exact",
            ),
            ServerIdentity(
                server_id="server-d",
                base_key="base-d",
                identity_key="identity-d",
                identity_class="MCP",
                canonical_server_id="canonical-group-2",
                rule="exact",
            ),
            ServerIdentity(
                server_id="server-e",
                base_key="base-e",
                identity_key="identity-e",
                identity_class="MCP",
                canonical_server_id="canonical-group-3",
                rule="exact",
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/identity/canonical-merge-depth")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_identities"] == 5, body
    assert body["canonical_groups"] == 3, body
    assert body["multi_member_groups"] == 1, body
    assert body["max_group_size"] == 3, body
    assert len(body["groups"][0]["members"]) == 3, body
    assert body["groups"][0]["member_count"] == 3, body
    assert body["groups"][0]["canonical_server_id"] == "canonical-group-1", body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for the identity canonical fanout service."""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            ServerIdentity(
                server_id="srv-a1",
                base_key="base-a",
                identity_key="identity-a1",
                identity_class="package",
                canonical_server_id="canonical-a",
                rule="canonical-rule",
            ),
            ServerIdentity(
                server_id="srv-a2",
                base_key="base-a",
                identity_key="identity-a2",
                identity_class="package",
                canonical_server_id="canonical-a",
                rule="canonical-rule",
            ),
            ServerIdentity(
                server_id="srv-a3",
                base_key="base-a",
                identity_key="identity-a3",
                identity_class="package",
                canonical_server_id="canonical-a",
                rule="canonical-rule",
            ),
            ServerIdentity(
                server_id="srv-b1",
                base_key="base-b",
                identity_key="identity-b1",
                identity_class="package",
                canonical_server_id="canonical-b",
                rule="canonical-rule",
            ),
        ]
    )
    s.commit()
    s.close()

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
    response = client.get("/api/identity/canonical-fanout")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_rows"] == 4, body
    assert body["canonical_count"] == 2, body
    assert body["multi_member_count"] == 1, body
    assert len(body["groups"]) == 2, body

    groups = body["groups"]
    assert groups[0]["canonical_server_id"] == "canonical-a", body
    assert groups[0]["member_count"] == 3, body
    assert len(groups[0]["members"]) == 3, body
    assert groups[1]["canonical_server_id"] == "canonical-b", body
    assert groups[1]["member_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
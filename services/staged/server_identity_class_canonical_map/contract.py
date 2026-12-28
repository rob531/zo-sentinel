"""Acceptance self-test for server_identity_class_canonical_map."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ServerIdentity

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.metadata.create_all(eng, checkfirst=True)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            ServerIdentity(
                server_id="sid-1",
                base_key="base-a",
                identity_key="identity-1",
                identity_class="class-a",
                canonical_server_id="canonical-a",
                rule="rule",
            ),
            ServerIdentity(
                server_id="sid-2",
                base_key="base-b",
                identity_key="identity-2",
                identity_class="class-a",
                canonical_server_id="canonical-a",
                rule="rule",
            ),
            ServerIdentity(
                server_id="sid-3",
                base_key="base-c",
                identity_key="identity-3",
                identity_class="class-b",
                canonical_server_id="canonical-b",
                rule="rule",
            ),
            ServerIdentity(
                server_id="sid-4",
                base_key="base-d",
                identity_key="identity-4",
                identity_class="class-b",
                canonical_server_id="canonical-b",
                rule="rule",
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
    response = client.get("/api/server-identity/canonical-map")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    assert body["canonical_clusters"][0]["member_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for the server_identity_base_key_conflicts service."""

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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    session = testing_session()
    session.add_all(
        [
            ServerIdentity(
                server_id="srv-1",
                base_key="gh.io/acme",
                identity_key="identity-a",
                identity_class="github",
                canonical_server_id="canonical-a",
                rule="github-owner",
            ),
            ServerIdentity(
                server_id="srv-2",
                base_key="gh.io/acme",
                identity_key="identity-b",
                identity_class="github",
                canonical_server_id="canonical-b",
                rule="github-owner",
            ),
            ServerIdentity(
                server_id="srv-3",
                base_key="gh.io/acme",
                identity_key="identity-a",
                identity_class="github",
                canonical_server_id="canonical-a",
                rule="github-owner",
            ),
            ServerIdentity(
                server_id="srv-4",
                base_key="gh.io/other",
                identity_key="identity-c",
                identity_class="github",
                canonical_server_id="canonical-c",
                rule="github-owner",
            ),
            ServerIdentity(
                server_id="srv-5",
                base_key="gh.io/unique",
                identity_key="identity-d",
                identity_class="github",
                canonical_server_id="canonical-d",
                rule="github-owner",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/identity/base-key-conflicts?limit=50")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_identity_rows"] == 5, body
    assert body["conflict_base_keys"] == 1, body
    assert len(body["conflicts"]) == 1, body

    conflict = body["conflicts"][0]
    assert conflict["base_key"] == "gh.io/acme", body
    assert conflict["member_count"] == 3, body
    assert sorted(conflict["identity_keys"]) == ["identity-a", "identity-b"], body
    assert sorted(conflict["canonical_server_ids"]) == [
        "canonical-a",
        "canonical-b",
    ], body
    assert sorted(conflict["server_ids"]) == ["srv-1", "srv-2", "srv-3"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
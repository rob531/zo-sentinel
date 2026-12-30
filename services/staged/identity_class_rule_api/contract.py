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
                server_id="srv-001",
                base_key="registry-a",
                identity_key="identity-001",
                identity_class="host",
                canonical_server_id="canonical-a",
                rule="rule-alpha",
            ),
            ServerIdentity(
                server_id="srv-002",
                base_key="registry-a",
                identity_key="identity-002",
                identity_class="host",
                canonical_server_id="canonical-a",
                rule="rule-alpha",
            ),
            ServerIdentity(
                server_id="srv-003",
                base_key="registry-b",
                identity_key="identity-003",
                identity_class="package",
                canonical_server_id="canonical-a",
                rule="rule-beta",
            ),
            ServerIdentity(
                server_id="srv-004",
                base_key="registry-b",
                identity_key="identity-004",
                identity_class="package",
                canonical_server_id="canonical-b",
                rule="rule-beta",
            ),
            ServerIdentity(
                server_id="srv-005",
                base_key="registry-c",
                identity_key="identity-005",
                identity_class="host",
                canonical_server_id="canonical-c",
                rule="rule-alpha",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/identity/class-breakdown")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_rows"] == 5, body
    assert body["distinct_canonical_ids"] == 3, body
    assert body["largest_groups"][0]["members"] == 3, body
    assert sum(bucket["count"] for bucket in body["by_rule"]) == 5, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
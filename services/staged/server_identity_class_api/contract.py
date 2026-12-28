"""Acceptance self-test for the staged server_identity_class_api service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, ServerIdentity

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            ServerIdentity(
                server_id="srv-alpha-1",
                base_key="base-alpha-1",
                identity_key="identity-alpha-1",
                identity_class="alpha",
                canonical_server_id="canonical-alpha-1",
                rule="rule-one",
            ),
            ServerIdentity(
                server_id="srv-alpha-2",
                base_key="base-alpha-2",
                identity_key="identity-alpha-2",
                identity_class="alpha",
                canonical_server_id="canonical-alpha-2",
                rule="rule-two",
            ),
            ServerIdentity(
                server_id="srv-beta-1",
                base_key="base-beta-1",
                identity_key="identity-beta-1",
                identity_class="beta",
                canonical_server_id="canonical-beta-1",
                rule="rule-one",
            ),
            McpServerRegistry(server_id="srv-alpha-1", name="Alpha 1", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv-alpha-2", name="Alpha 2", risk_tier="MEDIUM"),
            McpServerRegistry(server_id="srv-beta-1", name="Beta 1", risk_tier="LOW"),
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

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(test_app)
    response = client.get("/api/identity/classes")
    assert response.status_code == 200, response.text
    body = response.json()

    classes = body["classes"]
    assert len(classes) == 2, body
    assert sum(item["rows"] for item in classes if item["identity_class"] == "alpha") == 2, body
    assert abs(sum(item["share"] for item in classes) - 1.0) < 1e-6, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
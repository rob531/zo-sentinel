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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        session.add(McpServerRegistry(server_id="srv1", name="Server 1", risk_tier="HIGH"))
        session.add(McpServerRegistry(server_id="srv2", name="Server 2", risk_tier="HIGH"))
        session.add(McpServerRegistry(server_id="srv3", name="Server 3", risk_tier="LOW"))
        session.add(McpServerRegistry(server_id="srv4", name="Server 4", risk_tier="LOW"))
        session.add(
            ServerIdentity(
                server_id="srv1",
                base_key="server-1",
                identity_key="server-1",
                identity_class="ALIAS",
                canonical_server_id="srv1",
                rule="same-name",
            )
        )
        session.add(
            ServerIdentity(
                server_id="srv2",
                base_key="server-2",
                identity_key="server-1",
                identity_class="ALIAS",
                canonical_server_id="srv1",
                rule="same-name",
            )
        )
        session.add(
            ServerIdentity(
                server_id="srv3",
                base_key="server-3",
                identity_key="server-3",
                identity_class="CANONICAL",
                canonical_server_id="srv3",
                rule="canonical",
            )
        )
        session.commit()
    finally:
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
    response = client.get("/api/identity/classes")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["totals"]["servers"] == 4, body
    assert body["totals"]["classed"] == 3, body
    assert body["totals"]["unclassed"] == 1, body
    assert any(
        item["identity_class"] == "ALIAS" and item["servers"] == 2
        for item in body["classes"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
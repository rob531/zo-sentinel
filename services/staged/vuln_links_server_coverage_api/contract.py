from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, VulnLink

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv-linked", name="Linked", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv-unlinked", name="Unlinked", risk_tier="LOW"))
    session.add(McpServerRegistry(server_id="srv-other", name="Other", risk_tier="MEDIUM"))
    session.add(
        VulnLink(
            id=1,
            advisory_id="ADV-1",
            server_id="srv-linked",
            match_basis="package",
            match_confidence=0.95,
            match_value="linked-package",
        )
    )
    session.add(
        VulnLink(
            id=2,
            advisory_id="ADV-2",
            server_id="srv-linked",
            match_basis="repository",
            match_confidence=0.87,
            match_value="linked-repository",
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/vuln/server-coverage")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_servers"] == 3, body
    servers = {item["server_id"]: item for item in body["servers"]}

    linked = servers["srv-linked"]
    assert linked["link_count"] == 2, body
    assert linked["distinct_advisory_count"] == 2, body

    unlinked = servers["srv-unlinked"]
    assert unlinked["link_count"] == 0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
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
    session.add_all(
        [
            McpServerRegistry(server_id="srv1", name="Server 1", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv2", name="Server 2", risk_tier="HIGH"),
        ]
    )
    session.add_all(
        [
            VulnLink(
                id=1,
                advisory_id="ADV-1",
                server_id="srv1",
                match_basis="cve",
                match_value="CVE-1",
                match_confidence=0.9,
            ),
            VulnLink(
                id=2,
                advisory_id="ADV-2",
                server_id="srv2",
                match_basis="cve",
                match_value="CVE-2",
                match_confidence=0.8,
            ),
            VulnLink(
                id=3,
                advisory_id="ADV-3",
                server_id="srv1",
                match_basis="package",
                match_value="package-3",
                match_confidence=0.7,
            ),
            VulnLink(
                id=4,
                advisory_id="ADV-4",
                server_id="srv2",
                match_basis="package",
                match_value="package-4",
                match_confidence=0.4,
            ),
            VulnLink(
                id=5,
                advisory_id="ADV-5",
                server_id="srv1",
                match_basis="cve",
                match_value="CVE-5",
                match_confidence=0.3,
            ),
            VulnLink(
                id=6,
                advisory_id="ADV-6",
                server_id="srv2",
                match_basis="package",
                match_value="package-6",
                match_confidence=0.2,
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
    response = client.get("/api/vuln/links/match-confidence")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 6, body
    assert body["bands"]["high"] == 2, body
    assert body["bands"]["medium"] == 2, body
    assert body["bands"]["low"] == 2, body
    assert body["servers_with_links"] == 2, body
    assert len(body["by_basis"]) == 2, body
    assert body["null_count"] == 0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
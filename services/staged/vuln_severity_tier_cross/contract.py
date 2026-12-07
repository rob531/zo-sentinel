"""Acceptance self-test for the vuln severity-tier cross service."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, VulnAdvisory, VulnLink

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            VulnAdvisory(
                id=1,
                feed="test-feed",
                source_url="https://example.invalid/advisories/1",
                severity="HIGH",
                ecosystem="npm",
                package="left-pad",
                published_at=now,
                fetched_at=now,
            ),
            VulnAdvisory(
                id=2,
                feed="test-feed",
                source_url="https://example.invalid/advisories/2",
                severity="LOW",
                ecosystem="npm",
                package="example-package",
                published_at=now,
                fetched_at=now,
            ),
        ]
    )
    session.add_all(
        [
            McpServerRegistry(server_id="srv1", name="Server 1", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv2", name="Server 2", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv3", name="Server 3", risk_tier="LOW"),
        ]
    )
    session.add_all(
        [
            VulnLink(
                id=1,
                advisory_id=1,
                server_id="srv1",
                match_confidence=0.99,
                match_basis="package",
                match_value="left-pad",
                linked_at=now,
            ),
            VulnLink(
                id=2,
                advisory_id=1,
                server_id="srv2",
                match_confidence=0.95,
                match_basis="package",
                match_value="left-pad",
                linked_at=now,
            ),
            VulnLink(
                id=3,
                advisory_id=2,
                server_id="srv3",
                match_confidence=0.90,
                match_basis="package",
                match_value="example-package",
                linked_at=now,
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
    response = client.get("/api/vuln/severity-tier-cross")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["by_severity"]["HIGH"].get("HIGH") == 2, body
    assert sum(body["by_severity"]["HIGH"].values()) == 2, body
    assert body["by_severity"]["LOW"].get("LOW") == 1, body
    assert body["advisories"] == 2, body
    assert body["links"] == 3, body
    assert body["total_servers"] == 3, body

    session = testing_session()
    for model in (VulnLink, VulnAdvisory, McpServerRegistry):
        for row in session.query(model).all():
            session.delete(row)
    session.commit()
    session.close()

    response = client.get("/api/vuln/severity-tier-cross")
    assert response.status_code == 200, response.text
    empty_body = response.json()
    assert "by_severity" in empty_body, empty_body
    assert isinstance(empty_body["by_severity"], dict), empty_body
    assert empty_body["advisories"] == 0, empty_body
    assert empty_body["links"] == 0, empty_body
    assert empty_body["total_servers"] == 0, empty_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
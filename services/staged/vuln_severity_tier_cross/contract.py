"""Acceptance self-test for the vulnerability severity/risk-tier cross-tab service."""

from __future__ import annotations

import sys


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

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

    empty_response = client.get("/api/vuln/severity-tier-cross")
    assert empty_response.status_code == 200, empty_response.text
    empty_body = empty_response.json()
    assert empty_body["by_severity"] == {}, empty_body
    assert empty_body["advisories"] == 0, empty_body
    assert empty_body["links"] == 0, empty_body
    assert empty_body["total_servers"] == 0, empty_body

    session = TestingSession()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="srv-high",
                    name="High-risk server",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="srv-low",
                    name="Low-risk server",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="srv-medium",
                    name="Medium-risk server",
                    risk_tier="MEDIUM",
                ),
                VulnAdvisory(
                    id="adv-high",
                    feed="test-feed",
                    source_url="https://example.invalid/advisories/high",
                    severity="HIGH",
                    ecosystem="PyPI",
                    package="high-package",
                ),
                VulnAdvisory(
                    id="adv-low",
                    feed="test-feed",
                    source_url="https://example.invalid/advisories/low",
                    severity="LOW",
                    ecosystem="npm",
                    package="low-package",
                ),
                VulnLink(
                    id=1,
                    advisory_id="adv-high",
                    server_id="srv-high",
                    match_basis="package",
                    match_confidence=0.99,
                    match_value="high-package",
                ),
                VulnLink(
                    id=2,
                    advisory_id="adv-high",
                    server_id="srv-low",
                    match_basis="package",
                    match_confidence=0.95,
                    match_value="high-package",
                ),
                VulnLink(
                    id=3,
                    advisory_id="adv-low",
                    server_id="srv-medium",
                    match_basis="package",
                    match_confidence=0.90,
                    match_value="low-package",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    response = client.get("/api/vuln/severity-tier-cross")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["by_severity"]) >= {"HIGH", "LOW"}, body
    assert sum(body["by_severity"]["HIGH"].values()) == 2, body
    assert body["by_severity"]["HIGH"].get("HIGH") == 1, body
    assert body["by_severity"]["HIGH"].get("LOW") == 1, body
    assert sum(body["by_severity"]["LOW"].values()) == 1, body
    assert body["advisories"] == 2, body
    assert body["links"] == 3, body
    assert body["total_servers"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
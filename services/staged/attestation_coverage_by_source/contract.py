"""Acceptance self-test for the attestation coverage service."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, create_engine, insert
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    fixture_metadata = MetaData()
    attestations = Table(
        "mcp_attestations",
        fixture_metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("server_id", String, nullable=False),
        Column("attestation_type", String, nullable=False),
        Column("status", String, nullable=False),
        Column("issued_at", DateTime, nullable=False),
        Column("expires_at", DateTime),
        Column("decision_rule_version", String),
    )
    fixture_metadata.create_all(engine)

    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = datetime.utcnow()

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-alpha",
                name="Alpha",
                registry_source="github",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-beta",
                name="Beta",
                registry_source="npm",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-gamma",
                name="Gamma",
                registry_source="github",
                risk_tier="MEDIUM",
            ),
        ]
    )
    session.commit()
    session.execute(
        insert(attestations).values(
            [
                {
                    "server_id": "srv-alpha",
                    "attestation_type": "oauth",
                    "status": "active",
                    "issued_at": now - timedelta(days=2),
                    "expires_at": now + timedelta(days=28),
                    "decision_rule_version": "1.0",
                },
                {
                    "server_id": "srv-alpha",
                    "attestation_type": "oauth",
                    "status": "active",
                    "issued_at": now - timedelta(days=3),
                    "expires_at": now + timedelta(days=27),
                    "decision_rule_version": "1.0",
                },
                {
                    "server_id": "srv-beta",
                    "attestation_type": "oidc",
                    "status": "active",
                    "issued_at": now - timedelta(days=4),
                    "expires_at": now + timedelta(days=26),
                    "decision_rule_version": "1.1",
                },
                {
                    "server_id": "srv-gamma",
                    "attestation_type": "tls",
                    "status": "active",
                    "issued_at": now - timedelta(days=5),
                    "expires_at": now + timedelta(days=25),
                    "decision_rule_version": "1.2",
                },
            ]
        )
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

    with TestClient(app) as client:
        response = client.get("/api/attestations/coverage")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total"] == 4, body
    assert body["covered_servers"] == 3, body
    assert body["coverage_ratio"] == 0.75, body
    assert body["by_type"], body
    assert any(
        item["attestation_type"] == "oauth" and item["count"] == 2
        for item in body["by_type"]
    ), body
    assert body["by_source"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
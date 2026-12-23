"""contract.py -- the service's acceptance self-test (the LIVENESS gate).

Run: python -m services.staged.threat_association_verdict_distribution.contract
"""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    association_metadata = MetaData()
    association_table = Table(
        "mcp_threat_associations",
        association_metadata,
        Column("id", Integer, primary_key=True),
        Column("association_type", String(100), nullable=False),
        Column("server_id", String(255), nullable=False),
        Column("severity", String(50)),
        Column("confidence", Integer),
        Column("created_at", DateTime),
        Column("expires_at", DateTime),
    )

    Base.metadata.create_all(eng)
    association_metadata.create_all(eng)

    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        session.add(McpServerRegistry(server_id="srv1", name="Alpha", risk_tier="HIGH"))
        session.add(McpServerRegistry(server_id="srv2", name="Beta", risk_tier="LOW"))
        session.add(McpServerRegistry(server_id="srv3", name="Gamma", risk_tier="HIGH"))

        now = datetime.utcnow()
        session.execute(
            insert(association_table).values(
                association_type="malware",
                server_id="srv1",
                severity="HIGH",
                confidence=90,
                created_at=now,
                expires_at=now + timedelta(days=30),
            )
        )
        session.execute(
            insert(association_table).values(
                association_type="malware",
                server_id="srv2",
                severity="MEDIUM",
                confidence=80,
                created_at=now,
                expires_at=now + timedelta(days=30),
            )
        )
        session.execute(
            insert(association_table).values(
                association_type="phishing",
                server_id="srv3",
                severity="LOW",
                confidence=70,
                created_at=now,
                expires_at=now + timedelta(days=30),
            )
        )
        session.commit()
    finally:
        session.close()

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
    response = client.get("/api/threat/associations/summary")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body

    by_type = {item["type"]: item for item in body["by_type"]}
    assert by_type["malware"]["count"] == 2, body

    by_tier = {item["risk_tier"]: item["count"] for item in body["by_tier"]}
    assert by_tier["HIGH"] == 2, body
    assert by_tier["LOW"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
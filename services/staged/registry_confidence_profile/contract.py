"""Acceptance self-test for the registry confidence profile service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpServerRegistry(
            server_id="confidence-1",
            name="Trusted Server One",
            verdict="TRUSTED_GENERAL",
            confidence=0.9,
            registry_source="registry",
            risk_tier="LOW",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="confidence-2",
            name="Trusted Server Two",
            verdict="TRUSTED_GENERAL",
            confidence=0.8,
            registry_source="registry",
            risk_tier="LOW",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="confidence-3",
            name="High Risk Server",
            verdict="HIGH_RISK",
            confidence=0.2,
            registry_source="directory",
            risk_tier="HIGH",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="confidence-4",
            name="Unscored Server",
            verdict="HIGH_RISK",
            confidence=None,
            registry_source="manual",
            risk_tier="MEDIUM",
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
    response = client.get("/api/registry/confidence-profile")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_rows"] == 4, body
    assert len({item["verdict"] for item in body["by_verdict"]}) == 2, body
    assert sum(item["null_confidence"] for item in body["by_verdict"]) == 1, body
    assert sum(item["count"] for item in body["bands"]) == 4, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
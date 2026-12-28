"""Acceptance self-test for the vuln_link_linked_at_age_api service."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, VulnLink

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            VulnLink(
                id=1,
                advisory_id="advisory-1",
                server_id="server-1",
                match_basis="cve",
                match_value="CVE-2024-0001",
                match_confidence=0.95,
                linked_at=now - timedelta(days=1),
            ),
            VulnLink(
                id=2,
                advisory_id="advisory-2",
                server_id="server-2",
                match_basis="cve",
                match_value="CVE-2024-0002",
                match_confidence=0.95,
                linked_at=now - timedelta(days=10),
            ),
            VulnLink(
                id=3,
                advisory_id="advisory-3",
                server_id="server-3",
                match_basis="cve",
                match_value="CVE-2024-0003",
                match_confidence=0.95,
                linked_at=now - timedelta(days=60),
            ),
            VulnLink(
                id=4,
                advisory_id="advisory-4",
                server_id="server-4",
                match_basis="cve",
                match_value="CVE-2024-0004",
                match_confidence=0.95,
                linked_at=now - timedelta(days=200),
            ),
        ]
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
    response = client.get("/api/vuln/link-age", params={"days": 365})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 4, body
    assert body["buckets"][0]["bucket"] == "0-7", body
    assert body["buckets"][0]["link_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
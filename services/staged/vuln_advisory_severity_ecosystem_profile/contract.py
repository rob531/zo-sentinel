from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, VulnAdvisory, VulnLink

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    s.add(
        VulnAdvisory(
            id=1,
            feed="feed-a",
            summary="Advisory one",
            severity="critical",
            ecosystem="npm",
            package="package-a",
            affected_ranges="<1.0.0",
            aliases="alias-a",
            source_url="https://example.test/advisory/1",
            published_at=now - timedelta(days=10),
            fetched_at=now,
            identities="identity-a",
            content_hash="hash-a",
        )
    )
    s.add(
        VulnAdvisory(
            id=2,
            feed="feed-b",
            summary="Advisory two",
            severity="high",
            ecosystem="pypi",
            package="package-b",
            affected_ranges="<2.0.0",
            aliases="alias-b",
            source_url="https://example.test/advisory/2",
            published_at=now - timedelta(days=60),
            fetched_at=now,
            identities="identity-b",
            content_hash="hash-b",
        )
    )
    s.add(
        VulnAdvisory(
            id=3,
            feed="feed-a",
            summary="Advisory three",
            severity="medium",
            ecosystem="npm",
            package="package-c",
            affected_ranges="<3.0.0",
            aliases="alias-c",
            source_url="https://example.test/advisory/3",
            published_at=now - timedelta(days=120),
            fetched_at=now,
            identities="identity-c",
            content_hash="hash-c",
        )
    )
    s.add(
        VulnLink(
            id=1,
            advisory_id=1,
            server_id="srv1",
            match_basis="package",
            match_value="package-a",
            match_confidence=0.95,
            linked_at=now,
        )
    )
    s.add(
        VulnLink(
            id=2,
            advisory_id=2,
            server_id="srv1",
            match_basis="identity",
            match_value="identity-b",
            match_confidence=0.85,
            linked_at=now,
        )
    )
    s.commit()
    s.close()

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
    response = client.get("/api/profile/vuln-advisory-severity-ecosystem")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_advisories"] == 3, body
    assert len(body["by_severity"]) == 3, body
    assert body["linkage"]["advisories_linked"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
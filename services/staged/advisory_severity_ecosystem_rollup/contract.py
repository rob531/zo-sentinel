"""Acceptance self-test for the advisory severity ecosystem rollup service."""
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
    from app.models import Base, VulnAdvisory, VulnLink

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = testing_session()
    try:
        session.add_all(
            [
                VulnAdvisory(
                    id="contract-advisory-1",
                    feed="contract-feed",
                    summary="Contract advisory one",
                    severity="HIGH",
                    ecosystem="npm",
                    package="contract-package-1",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.invalid/advisory/1",
                    published_at=now,
                    fetched_at=now,
                    identities=[],
                    content_hash="contract-content-hash-1",
                ),
                VulnAdvisory(
                    id="contract-advisory-2",
                    feed="contract-feed",
                    summary="Contract advisory two",
                    severity="HIGH",
                    ecosystem="pypi",
                    package="contract-package-2",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.invalid/advisory/2",
                    published_at=now,
                    fetched_at=now,
                    identities=[],
                    content_hash="contract-content-hash-2",
                ),
                VulnAdvisory(
                    id="contract-advisory-3",
                    feed="contract-feed",
                    summary="Contract advisory three",
                    severity="LOW",
                    ecosystem="npm",
                    package="contract-package-3",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.invalid/advisory/3",
                    published_at=now,
                    fetched_at=now,
                    identities=[],
                    content_hash="contract-content-hash-3",
                ),
                VulnAdvisory(
                    id="contract-advisory-4",
                    feed="contract-feed",
                    summary="Contract advisory four",
                    severity="LOW",
                    ecosystem="pypi",
                    package="contract-package-4",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.invalid/advisory/4",
                    published_at=now,
                    fetched_at=now,
                    identities=[],
                    content_hash="contract-content-hash-4",
                ),
            ]
        )
        session.add(
            VulnLink(
                advisory_id="contract-advisory-1",
                server_id="contract-server-1",
                match_basis="package",
                match_value="contract-package-1",
                match_confidence=0.99,
            )
        )
        session.commit()
    finally:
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
    response = client.get("/api/advisories/severity-ecosystem")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_advisories"] == 4, body
    assert len(body["by_severity"]) == 2, body
    assert body["linked_advisories"] == 1, body
    assert body["unlinked_advisories"] == 3, body
    assert any(
        entry["linked_servers"] >= 1 for entry in body["by_ecosystem"]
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
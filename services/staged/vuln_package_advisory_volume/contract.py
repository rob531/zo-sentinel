"""Acceptance self-test for the vuln_package_advisory_volume service."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, VulnAdvisory, VulnLink

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            VulnAdvisory(
                id=101,
                feed="test-feed",
                summary="Advisory for alpha",
                severity="HIGH",
                ecosystem="npm",
                package="alpha",
                source_url="https://example.test/advisories/101",
                published_at=datetime(2024, 1, 1, 12, 0, 0),
                fetched_at=datetime(2024, 1, 1, 12, 0, 0),
            ),
            VulnAdvisory(
                id=102,
                feed="test-feed",
                summary="Advisory for alpha",
                severity="MEDIUM",
                ecosystem="npm",
                package="alpha",
                source_url="https://example.test/advisories/102",
                published_at=datetime(2024, 1, 2, 12, 0, 0),
                fetched_at=datetime(2024, 1, 2, 12, 0, 0),
            ),
            VulnAdvisory(
                id=103,
                feed="test-feed",
                summary="Advisory for beta",
                severity="LOW",
                ecosystem="npm",
                package="beta",
                source_url="https://example.test/advisories/103",
                published_at=datetime(2024, 1, 3, 12, 0, 0),
                fetched_at=datetime(2024, 1, 3, 12, 0, 0),
            ),
        ]
    )
    session.flush()
    session.add_all(
        [
            VulnLink(
                id=201,
                advisory_id=101,
                match_basis="package",
                match_value="alpha",
                match_confidence=1.0,
                linked_at=datetime(2024, 1, 4, 12, 0, 0),
                server_id="server-1",
            ),
            VulnLink(
                id=202,
                advisory_id=103,
                match_basis="package",
                match_value="beta",
                match_confidence=1.0,
                linked_at=datetime(2024, 1, 4, 12, 0, 0),
                server_id="server-2",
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
    response = client.get("/api/vuln/package-volume?limit=50")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["packages"]) == 2, body

    alpha = next(item for item in body["packages"] if item["package"] == "alpha")
    assert alpha["advisories"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
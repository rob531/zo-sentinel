"""Acceptance self-test for vuln_advisory_package_top_publishers."""

from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import VulnAdvisory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            VulnAdvisory(
                id="vuln-lodash-critical",
                feed="npm",
                summary="Critical lodash advisory",
                severity="critical",
                ecosystem="npm",
                package="lodash",
                affected_ranges=[{"version": "<4.17.21"}],
                aliases=[],
                source_url="https://example.test/lodash-critical",
                published_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                fetched_at=now,
                identities=[],
                content_hash="vuln-lodash-critical",
            ),
            VulnAdvisory(
                id="vuln-lodash-medium",
                feed="npm",
                summary="Medium lodash advisory",
                severity="medium",
                ecosystem="npm",
                package="lodash",
                affected_ranges=[{"version": "<4.17.20"}],
                aliases=[],
                source_url="https://example.test/lodash-medium",
                published_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                fetched_at=now,
                identities=[],
                content_hash="vuln-lodash-medium",
            ),
            VulnAdvisory(
                id="vuln-requests-high",
                feed="pypi",
                summary="High requests advisory",
                severity="high",
                ecosystem="pypi",
                package="requests",
                affected_ranges=[{"version": "<2.32.0"}],
                aliases=[],
                source_url="https://example.test/requests-high",
                published_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
                fetched_at=now,
                identities=[],
                content_hash="vuln-requests-high",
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

    response = TestClient(app).get("/api/vuln-advisories/top-packages")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["limit"] == 25, body
    assert len(body["packages"]) == 2, body
    assert body["packages"][0]["package"] == "lodash", body
    assert body["packages"][0]["count"] == 2, body
    assert body["packages"][0]["max_severity_rank"] == 4, body

    engine.dispose()
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
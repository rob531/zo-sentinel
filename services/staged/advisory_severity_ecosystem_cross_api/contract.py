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
    from app.models import VulnAdvisory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False)

    session = TestingSession()
    try:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                VulnAdvisory(
                    id=1,
                    feed="test-feed",
                    summary="npm advisory one",
                    severity="HIGH",
                    ecosystem="npm",
                    package="left-pad",
                    affected_ranges="[]",
                    aliases="[]",
                    source_url="https://example.test/npm-1",
                    published_at=now,
                    fetched_at=now,
                    identities="[]",
                    content_hash="hash-1",
                ),
                VulnAdvisory(
                    id=2,
                    feed="test-feed",
                    summary="npm advisory two",
                    severity="HIGH",
                    ecosystem="npm",
                    package="right-pad",
                    affected_ranges="[]",
                    aliases="[]",
                    source_url="https://example.test/npm-2",
                    published_at=now,
                    fetched_at=now,
                    identities="[]",
                    content_hash="hash-2",
                ),
                VulnAdvisory(
                    id=3,
                    feed="test-feed",
                    summary="pypi advisory one",
                    severity="HIGH",
                    ecosystem="pypi",
                    package="requests",
                    affected_ranges="[]",
                    aliases="[]",
                    source_url="https://example.test/pypi-1",
                    published_at=now,
                    fetched_at=now,
                    identities="[]",
                    content_hash="hash-3",
                ),
                VulnAdvisory(
                    id=4,
                    feed="test-feed",
                    summary="pypi advisory two",
                    severity="CRITICAL",
                    ecosystem="pypi",
                    package="urllib3",
                    affected_ranges="[]",
                    aliases="[]",
                    source_url="https://example.test/pypi-2",
                    published_at=now,
                    fetched_at=now,
                    identities="[]",
                    content_hash="hash-4",
                ),
            ]
        )
        session.commit()
    finally:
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

    client = TestClient(app)
    response = client.get("/api/advisories/severity-ecosystem-cross")
    assert response.status_code == 200, response.text

    body = response.json()
    cells = body["cells"]
    assert sum(cell["count"] for cell in cells) == 4, body
    assert body["generated_from_rowcount"] == 4, body
    assert any(
        cell["severity"] == "HIGH"
        and cell["ecosystem"] == "npm"
        and cell["count"] == 2
        for cell in cells
    ), body
    assert body["totals_by_severity"].get("HIGH") == 3, body
    assert body["totals_by_severity"].get("CRITICAL") == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Acceptance self-test for the vuln advisory identities mix API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, VulnAdvisory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    try:
        session.add(
            VulnAdvisory(
                id="va-empty-identities",
                feed="acceptance",
                source_url="https://example.test/advisories/empty",
                identities=None,
            )
        )
        session.add(
            VulnAdvisory(
                id="va-cve-identities",
                feed="acceptance",
                source_url="https://example.test/advisories/cve",
                identities={"cve": ["CVE-2024-0001"]},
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
    response = client.get("/api/vuln-advisories/identities-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 2, body
    assert body["scanned"] == 2, body
    assert body["empty_bucket_count"] == 1, body
    assert len({item["bucket"] for item in body["buckets"]}) >= 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
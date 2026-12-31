"""Acceptance self-test for the package provenance version-age API."""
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
    from app.models import Base, McpPackageProvenance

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
                McpPackageProvenance(
                    server_id="srv-provenance-1",
                    ecosystem="npm",
                    package="alpha-package",
                    package_version="1.0.0",
                    attestation=True,
                    checked_at=now,
                    repo_url="https://example.test/alpha",
                    listing_url="https://example.test/listing/alpha",
                ),
                McpPackageProvenance(
                    server_id="srv-provenance-1",
                    ecosystem="npm",
                    package="beta-package",
                    package_version="1.1.0",
                    attestation=False,
                    checked_at=now,
                    repo_url="https://example.test/beta",
                    listing_url="https://example.test/listing/beta",
                ),
                McpPackageProvenance(
                    server_id="srv-provenance-2",
                    ecosystem="pypi",
                    package="gamma-package",
                    package_version="2.0.0",
                    attestation=True,
                    checked_at=now,
                    repo_url="https://example.test/gamma",
                    listing_url="https://example.test/listing/gamma",
                ),
            ]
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
    response = client.get("/api/provenance/version-age")
    assert response.status_code == 200, response.text

    body = response.json()
    ecosystems = body["ecosystems"]
    assert len(ecosystems) == 2, body

    npm = next(item for item in ecosystems if item["ecosystem"] == "npm")
    assert npm["total"] == 2, body
    assert 0 <= npm["attestation_rate"] <= 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
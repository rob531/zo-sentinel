"""Acceptance self-test for server_package_provenance_rollup_api."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpPackageProvenance

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpPackageProvenance(
                server_id="srv-npm-1",
                ecosystem="npm",
                package="alpha",
                package_version="1.0.0",
                listing_url="https://npm.example/alpha",
                repo_url="https://github.com/example/alpha",
                attestation="attested",
                trail="registry",
                source="registry",
                checked_at=now,
            ),
            McpPackageProvenance(
                server_id="srv-npm-2",
                ecosystem="npm",
                package="beta",
                package_version="2.0.0",
                listing_url="https://npm.example/beta",
                repo_url="",
                attestation="",
                trail="registry",
                source="registry",
                checked_at=now,
            ),
            McpPackageProvenance(
                server_id="srv-pypi-1",
                ecosystem="pypi",
                package="gamma",
                package_version="3.0.0",
                listing_url="https://pypi.example/gamma",
                repo_url="https://github.com/example/gamma",
                attestation="",
                trail="registry",
                source="registry",
                checked_at=now - timedelta(days=45),
            ),
            McpPackageProvenance(
                server_id="srv-unknown-1",
                ecosystem=None,
                package="delta",
                package_version="4.0.0",
                listing_url="https://example.invalid/delta",
                repo_url="",
                attestation="",
                trail="registry",
                source="registry",
                checked_at=now,
            ),
        ]
    )
    session.commit()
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
    response = client.get("/api/provenance/ecosystems")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_ecosystems"] == 3, body
    ecosystems = body["ecosystems"]
    npm = next(item for item in ecosystems if item["ecosystem"] == "npm")
    assert npm["package_count"] == 2, body
    assert npm["attested_count"] == 1, body
    assert npm["attestation_rate"] == 0.5, body

    expected_keys = {
        "ecosystem",
        "server_count",
        "package_count",
        "version_count",
        "attested_count",
        "attestation_rate",
        "with_repo_url_count",
        "stale_count",
    }
    for item in ecosystems:
        assert set(item) == expected_keys, item

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
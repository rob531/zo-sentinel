"""Acceptance self-test for the package provenance attestation rollup service."""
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
    from app.models import Base, McpPackageProvenance

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpPackageProvenance(
                server_id="contract-server-1",
                ecosystem="npm",
                package="alpha-package",
                package_version="1.0.0",
                listing_url="https://registry.npmjs.org/alpha-package",
                repo_url="https://github.com/example/alpha-package",
                attestation="attested-alpha",
                trail="contract-seed",
                source="contract",
                checked_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
            ),
            McpPackageProvenance(
                server_id="contract-server-2",
                ecosystem="npm",
                package="alpha-package",
                package_version="2.0.0",
                listing_url="https://registry.npmjs.org/alpha-package",
                repo_url="https://github.com/example/alpha-package",
                attestation="attested-alpha-v2",
                trail="contract-seed",
                source="contract",
                checked_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            ),
            McpPackageProvenance(
                server_id="contract-server-3",
                ecosystem="npm",
                package="beta-package",
                package_version="1.0.0",
                listing_url="https://registry.npmjs.org/beta-package",
                repo_url="",
                attestation="",
                trail="contract-seed",
                source="contract",
                checked_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
            ),
            McpPackageProvenance(
                server_id="contract-server-4",
                ecosystem="pypi",
                package="gamma-package",
                package_version="1.0.0",
                listing_url="https://pypi.org/project/gamma-package",
                repo_url="https://github.com/example/gamma-package",
                attestation="attested-gamma",
                trail="contract-seed",
                source="contract",
                checked_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    with TestClient(app) as client:
        response = client.get("/api/provenance/attestation-rollup")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total_rows"] == 4, body
    buckets = {bucket["ecosystem"]: bucket for bucket in body["ecosystems"]}
    assert "npm" in buckets, body
    npm_bucket = buckets["npm"]
    assert npm_bucket["rows"] == 3, body
    assert npm_bucket["attested_rows"] == 2, body
    assert npm_bucket["distinct_packages"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
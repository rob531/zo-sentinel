"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run: python -m services.staged.mcp_package_provenance_attestation_coverage_api.contract
"""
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
    from app.models import Base, McpPackageProvenance, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    try:
        session.add_all(
            [
                McpServerRegistry(server_id="srv-npm-1", name="NPM One"),
                McpServerRegistry(server_id="srv-npm-2", name="NPM Two"),
                McpServerRegistry(server_id="srv-pypi-1", name="PyPI One"),
                McpPackageProvenance(
                    server_id="srv-npm-1",
                    ecosystem="npm",
                    package="attested-package",
                    package_version="1.0.0",
                    attestation="sigstore",
                    checked_at=now - timedelta(days=2),
                ),
                McpPackageProvenance(
                    server_id="srv-npm-2",
                    ecosystem="npm",
                    package="unattested-package",
                    package_version="2.0.0",
                    attestation=None,
                    checked_at=now - timedelta(days=1),
                ),
                McpPackageProvenance(
                    server_id="srv-pypi-1",
                    ecosystem="pypi",
                    package="attested-python-package",
                    package_version="3.0.0",
                    attestation="sigstore",
                    checked_at=now - timedelta(days=3),
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/provenance/attestation-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["summary"]["total_rows"] == 3, body

    by_ecosystem = body["by_ecosystem"]
    assert len(by_ecosystem) == 2, body

    npm = next(item for item in by_ecosystem if item["ecosystem"] == "npm")
    assert npm["coverage_pct"] == 50.0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
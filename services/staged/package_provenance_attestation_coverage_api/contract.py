"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run: python -m services.staged.package_provenance_attestation_coverage_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime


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

    s = TestingSession()
    s.add_all(
        [
            McpPackageProvenance(
                server_id="srv1",
                ecosystem="npm",
                package="alpha",
                package_version="1.0.0",
                attestation="sig-alpha",
                checked_at=datetime(2025, 1, 1),
            ),
            McpPackageProvenance(
                server_id="srv2",
                ecosystem="npm",
                package="beta",
                package_version="2.0.0",
                attestation="sig-beta",
                checked_at=datetime(2025, 1, 2),
            ),
            McpPackageProvenance(
                server_id="srv3",
                ecosystem="pypi",
                package="gamma",
                package_version="3.0.0",
                attestation="sig-gamma",
                checked_at=datetime(2025, 1, 3),
            ),
            McpPackageProvenance(
                server_id="srv4",
                ecosystem="pypi",
                package="delta",
                package_version="4.0.0",
                attestation=None,
                checked_at=datetime(2025, 1, 4),
            ),
        ]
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

    with TestClient(app) as client:
        response = client.get("/api/provenance/attestation-coverage")
        assert response.status_code == 200, response.text
        body = response.json()
        assert len(body["ecosystems"]) == 2, body
        assert sum(item["attested"] for item in body["ecosystems"]) == 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
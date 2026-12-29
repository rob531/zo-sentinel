"""Acceptance self-test for the package provenance ecosystem API."""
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
    from app.models import McpPackageProvenance

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpPackageProvenance(
                server_id="srv-npm-1",
                ecosystem="npm",
                package="alpha",
                package_version="1.0.0",
                listing_url="https://registry.npmjs.org/alpha",
                repo_url="https://github.com/example/alpha",
                attestation="valid",
                trail=None,
                source="registry",
                checked_at=datetime(2025, 1, 1, 12, 0, 0),
            ),
            McpPackageProvenance(
                server_id="srv-npm-2",
                ecosystem="npm",
                package="beta",
                package_version="2.0.0",
                listing_url="https://registry.npmjs.org/beta",
                repo_url="https://github.com/example/beta",
                attestation="",
                trail=None,
                source="registry",
                checked_at=datetime(2025, 1, 2, 12, 0, 0),
            ),
            McpPackageProvenance(
                server_id="srv-npm-3",
                ecosystem="npm",
                package="gamma",
                package_version="3.0.0",
                listing_url="https://registry.npmjs.org/gamma",
                repo_url="https://github.com/example/gamma",
                attestation="valid",
                trail=None,
                source="registry",
                checked_at=datetime(2025, 1, 3, 12, 0, 0),
            ),
            McpPackageProvenance(
                server_id="srv-pypi-1",
                ecosystem="pypi",
                package="delta",
                package_version="4.0.0",
                listing_url="https://pypi.org/project/delta/",
                repo_url="https://github.com/example/delta",
                attestation="valid",
                trail=None,
                source="registry",
                checked_at=datetime(2025, 1, 4, 12, 0, 0),
            ),
            McpPackageProvenance(
                server_id="srv-pypi-2",
                ecosystem="pypi",
                package="epsilon",
                package_version="5.0.0",
                listing_url="https://pypi.org/project/epsilon/",
                repo_url="https://github.com/example/epsilon",
                attestation="valid",
                trail=None,
                source="registry",
                checked_at=datetime(2025, 1, 5, 12, 0, 0),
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

    with TestClient(app) as client:
        response = client.get(
            "/api/supply-chain/provenance-ecosystem-mix"
        )
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["total_servers"] == 5, body

        ecosystems = {
            item["ecosystem"]: item for item in body["ecosystems"]
        }
        assert ecosystems["npm"]["servers"] == 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
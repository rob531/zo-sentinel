"""Acceptance self-test for the MCP package provenance ecosystem mix API."""
from __future__ import annotations

import sys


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpPackageProvenance(
                server_id="srv-npm-1",
                ecosystem="npm",
                package="@example/alpha",
                package_version="1.0.0",
                listing_url="https://registry.npmjs.org/@example/alpha",
                repo_url="https://github.com/example/alpha",
                attestation="attestation-npm-1",
                trail="registry",
                source="npm",
            ),
            McpPackageProvenance(
                server_id="srv-npm-2",
                ecosystem="npm",
                package="@example/beta",
                package_version="2.0.0",
                listing_url="https://registry.npmjs.org/@example/beta",
                repo_url="https://github.com/example/beta",
                attestation="attestation-npm-2",
                trail="registry",
                source="npm",
            ),
            McpPackageProvenance(
                server_id="srv-pypi-1",
                ecosystem="pypi",
                package="example-gamma",
                package_version="3.0.0",
                listing_url="https://pypi.org/project/example-gamma",
                repo_url="https://github.com/example/gamma",
                attestation="attestation-pypi-1",
                trail="registry",
                source="pypi",
            ),
            McpPackageProvenance(
                server_id="srv-pypi-2",
                ecosystem="pypi",
                package="example-delta",
                package_version="4.0.0",
                listing_url="https://pypi.org/project/example-delta",
                repo_url="https://github.com/example/delta",
                attestation=None,
                trail="registry",
                source="pypi",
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
    response = client.get("/api/provenance/ecosystem-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["ecosystems_count"] == 2, body
    assert body["total_provenance"] == 4, body

    ecosystems = {item["ecosystem"]: item for item in body["ecosystems"]}
    assert ecosystems["npm"]["provenance_count"] == 2, body
    assert ecosystems["npm"]["attested_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
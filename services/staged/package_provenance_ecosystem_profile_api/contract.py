"""Acceptance self-test for the package provenance ecosystem profile service."""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpPackageProvenance(
            server_id="srv1",
            ecosystem="npm",
            package="left-pad",
            package_version="1.0.0",
            attestation="valid-signature",
            repo_url="https://github.com/example/left-pad",
            trail='{"source":"registry","verified":true}',
            source="registry",
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="srv1",
            ecosystem="npm",
            package="lodash",
            package_version="4.17.21",
            trail='{"source":"registry","verified":false}',
            source="registry",
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="srv2",
            ecosystem="pypi",
            package="requests",
            package_version="2.31.0",
            repo_url="https://github.com/psf/requests",
            trail='{"source":"index","verified":true}',
            source="index",
        )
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
    response = client.get("/api/provenance/ecosystem-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    ecosystems = body["ecosystems"]
    assert sum(item["rows"] for item in ecosystems) == 3, body
    assert sum(item["attested"] for item in ecosystems) == 1, body
    assert body["totals"]["rows"] == 3, body
    assert body["totals"]["ecosystems"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
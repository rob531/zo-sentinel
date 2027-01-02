"""Acceptance self-test for the provenance trail-depth service."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpPackageProvenance(
            server_id="prov-srv-1",
            ecosystem="npm",
            package="attested-package",
            package_version="1.0.0",
            listing_url="https://registry.npmjs.org/attested-package",
            repo_url="https://github.com/example/attested-package",
            attestation="sigstore",
            trail=[
                {"step": "source", "value": "github"},
                {"step": "build", "value": "ci"},
                {"step": "publish", "value": "npm"},
            ],
            checked_at=datetime.utcnow(),
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="prov-srv-2",
            ecosystem="npm",
            package="unattested-npm-package",
            package_version="1.0.0",
            checked_at=datetime.utcnow(),
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="prov-srv-3",
            ecosystem="pypi",
            package="unattested-pypi-package",
            package_version="1.0.0",
            checked_at=datetime.utcnow(),
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="prov-srv-4",
            ecosystem="pypi",
            package="second-pypi-package",
            package_version="2.0.0",
            checked_at=datetime.utcnow(),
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
    response = client.get("/api/provenance/trail-depth")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 4, body
    assert body["attested"] == 1, body
    assert len(body["ecosystems"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
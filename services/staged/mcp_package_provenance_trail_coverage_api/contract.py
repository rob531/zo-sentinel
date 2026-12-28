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
    session.add(
        McpPackageProvenance(
            server_id="srv-attested-trailed",
            attestation="sigstore:verified",
            trail='{"attestation": "sigstore:verified", "steps": 3}',
            ecosystem="npm",
            package="verified-package",
            package_version="1.0.0",
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="srv-attested-only",
            attestation="sigstore:verified",
            trail=None,
            ecosystem="npm",
            package="attested-package",
            package_version="1.0.0",
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="srv-trail-only",
            attestation=None,
            trail='{"steps": 1}',
            ecosystem="npm",
            package="trail-package",
            package_version="1.0.0",
        )
    )
    session.add(
        McpPackageProvenance(
            server_id="srv-empty",
            attestation=None,
            trail=None,
            ecosystem="npm",
            package="empty-package",
            package_version="1.0.0",
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/provenance/trail-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    assert body["servers"] == 4, body
    assert sum(item["count"] for item in body["classes"] if item["class"] == "attested") == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.package_provenance_attestation_rollup_api.contract
"""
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
            id=1,
            server_id="srv-provenance-1",
            ecosystem="npm",
            package="fully-attested-package",
            package_version="1.0.0",
            listing_url="https://registry.npmjs.org/fully-attested-package",
            repo_url="https://github.com/example/fully-attested-package",
            attestation="sigstore:example",
            trail={"source": "registry", "steps": ["download", "verify"]},
            source="acceptance-test",
        )
    )
    session.add(
        McpPackageProvenance(
            id=2,
            server_id="srv-provenance-2",
            ecosystem="npm",
            package="unattested-package",
            package_version="2.0.0",
            listing_url="https://registry.npmjs.org/unattested-package",
            repo_url=None,
            attestation=None,
            trail=None,
            source="acceptance-test",
        )
    )
    session.add(
        McpPackageProvenance(
            id=3,
            server_id="srv-provenance-3",
            ecosystem="npm",
            package="empty-attestation-package",
            package_version="3.0.0",
            listing_url="https://registry.npmjs.org/empty-attestation-package",
            repo_url=None,
            attestation="",
            trail=None,
            source="acceptance-test",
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
    response = client.get("/api/provenance/coverage")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 3, body
    assert body["distinct_servers"] == 3, body
    assert len(body["by_ecosystem"]) == 1, body

    bucket = body["by_ecosystem"][0]
    assert bucket["ecosystem"] == "npm", body
    assert bucket["total"] == 3, body
    assert bucket["with_attestation"] == 1, body
    assert bucket["with_repo_url"] == 1, body
    assert bucket["with_trail"] == 1, body
    assert bucket["coverage_pct"] == round(100.0 * 1 / 3, 2), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
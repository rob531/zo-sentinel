"""Acceptance self-test for package provenance repo-presence coverage."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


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
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = testing_session()
    s.add_all(
        [
            McpPackageProvenance(
                server_id="srv-npm-1",
                ecosystem="npm",
                package="example-npm-package",
                package_version="1.0.0",
                repo_url="https://github.com/example/example-npm-package",
                attestation="present",
                trail=None,
                checked_at=datetime.now(timezone.utc),
            ),
            McpPackageProvenance(
                server_id="srv-npm-2",
                ecosystem="npm",
                package="another-npm-package",
                package_version="2.0.0",
                repo_url=None,
                attestation=None,
                trail=None,
                checked_at=datetime.now(timezone.utc),
            ),
            McpPackageProvenance(
                server_id="srv-pypi-1",
                ecosystem="pypi",
                package="example-pypi-package",
                package_version="1.0.0",
                repo_url="https://github.com/example/example-pypi-package",
                attestation=None,
                trail=None,
                checked_at=datetime.now(timezone.utc),
            ),
        ]
    )
    s.commit()
    s.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/provenance/coverage-by-ecosystem")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_rows"] == 3, body

    ecosystems = {entry["ecosystem"]: entry for entry in body["ecosystems"]}
    assert ecosystems["npm"]["rows"] == 2, body
    assert ecosystems["npm"]["repo_url_coverage"] == 0.5, body
    assert ecosystems["pypi"]["attestation_coverage"] == 0.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
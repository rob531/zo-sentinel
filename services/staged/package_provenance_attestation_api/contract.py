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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    checked_at = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        McpPackageProvenance(
            server_id="srv-a",
            ecosystem="npm",
            package="pkg-a",
            package_version="1.0.0",
            listing_url="https://registry.example/pkg-a",
            repo_url="https://github.example/pkg-a",
            attestation="valid",
            trail="registry",
            source="test",
            checked_at=checked_at,
        )
    )
    s.add(
        McpPackageProvenance(
            server_id="srv-b",
            ecosystem="npm",
            package="pkg-b",
            package_version="2.0.0",
            listing_url="https://registry.example/pkg-b",
            repo_url="https://github.example/pkg-b",
            attestation="",
            trail="registry",
            source="test",
            checked_at=checked_at,
        )
    )
    s.add(
        McpPackageProvenance(
            server_id="srv-a",
            ecosystem="pypi",
            package="pkg-c",
            package_version="3.0.0",
            listing_url="https://registry.example/pkg-c",
            repo_url="",
            attestation="valid",
            trail="registry",
            source="test",
            checked_at=checked_at,
        )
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

    client = TestClient(app)
    response = client.get("/api/provenance/attestation-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    ecosystems = body["ecosystems"]
    assert len(ecosystems) == 2, body
    assert body["total_rows"] == 3, body

    by_ecosystem = {row["ecosystem"]: row for row in ecosystems}
    assert set(by_ecosystem) == {"npm", "pypi"}, body

    seeded_non_empty_attestations = 2
    for row in ecosystems:
        assert row["with_attestation"] <= seeded_non_empty_attestations, body
        assert 0 <= row["attestation_rate"] <= 1, body

    assert by_ecosystem["npm"]["with_attestation"] == 1, body
    assert by_ecosystem["pypi"]["with_attestation"] == 1, body
    assert by_ecosystem["npm"]["with_repo_url"] == 2, body
    assert by_ecosystem["pypi"]["with_repo_url"] == 0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
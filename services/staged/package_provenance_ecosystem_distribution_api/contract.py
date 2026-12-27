"""Contract acceptance self-test for package provenance ecosystem distribution."""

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
                server_id="srv1",
                ecosystem="npm",
                package="package-a",
                package_version="1.0.0",
            ),
            McpPackageProvenance(
                server_id="srv2",
                ecosystem="npm",
                package="package-b",
                package_version="1.0.0",
            ),
            McpPackageProvenance(
                server_id="srv3",
                ecosystem="npm",
                package="package-c",
                package_version="2.0.0",
            ),
            McpPackageProvenance(
                server_id="srv1",
                ecosystem="npm",
                package="package-d",
                package_version="2.1.0",
            ),
            McpPackageProvenance(
                server_id="srv4",
                ecosystem="pypi",
                package="package-e",
                package_version="0.1.0",
            ),
        ]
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
    response = client.get("/api/provenance/ecosystem-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 5, body
    assert len(body["ecosystems"]) == 2, body

    npm = next(entry for entry in body["ecosystems"] if entry["ecosystem"] == "npm")
    assert npm["rows"] == 4, body
    assert npm["servers"] == 3, body
    assert npm["packages"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
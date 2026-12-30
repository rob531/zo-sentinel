"""Acceptance self-test for the provenance checked-at-age API."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpPackageProvenance, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    checked_at = [
        now,
        now - timedelta(days=3),
        now - timedelta(days=10),
        now - timedelta(days=40),
    ]

    session = TestingSession()
    try:
        for index, (server_id, ecosystem, age) in enumerate(
            [
                ("srv-1", "npm", checked_at[0]),
                ("srv-2", "npm", checked_at[1]),
                ("srv-3", "pypi", checked_at[2]),
                ("srv-4", "pypi", checked_at[3]),
            ],
            start=1,
        ):
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    name=f"Server {index}",
                    risk_tier="HIGH" if index <= 2 else "LOW",
                )
            )
            session.add(
                McpPackageProvenance(
                    id=index,
                    server_id=server_id,
                    ecosystem=ecosystem,
                    package=f"package-{index}",
                    package_version="1.0.0",
                    checked_at=age,
                )
            )
        session.commit()
    finally:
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

    client = TestClient(app)
    response = client.get("/api/provenance/checked-at-age")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 4, body
    assert body["distinct_servers"] == 4, body
    assert sum(
        row["count"] for row in body["bands"] if row["band"] == ">30d"
    ) == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
"""Contract acceptance test for the server identity class mix API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ServerIdentity

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            ServerIdentity(
                server_id="srv-1",
                base_key="github.com/example/project",
                identity_key="github.com/example/project",
                identity_class="repository",
                canonical_server_id="canonical-1",
                rule="repository_path",
            ),
            ServerIdentity(
                server_id="srv-2",
                base_key="github.com/example/project",
                identity_key="github.com/example/project",
                identity_class="repository",
                canonical_server_id="canonical-1",
                rule="repository_path",
            ),
            ServerIdentity(
                server_id="srv-3",
                base_key="npm:@example/package",
                identity_key="npm:@example/package",
                identity_class="package",
                canonical_server_id="canonical-2",
                rule="package_name",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/identity/class-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert any(
        item["identity_class"] == "repository" and item["count"] == 2
        for item in body["by_class"]
    ), body
    assert abs(body["canonicalisation_ratio"] - (2 / 3)) < 1e-9, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
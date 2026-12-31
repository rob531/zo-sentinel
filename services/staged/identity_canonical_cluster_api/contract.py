from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, ServerIdentity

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
            ServerIdentity(
                server_id="srv-a1",
                base_key="base-a",
                identity_key="alias-a1",
                identity_class="hostname",
                canonical_server_id="canonical-a",
                rule="exact-host",
            ),
            ServerIdentity(
                server_id="srv-a2",
                base_key="base-a",
                identity_key="alias-a2",
                identity_class="package",
                canonical_server_id="canonical-a",
                rule="exact-host",
            ),
            ServerIdentity(
                server_id="srv-a3",
                base_key="base-a",
                identity_key="alias-a3",
                identity_class="repository",
                canonical_server_id="canonical-a",
                rule="exact-host",
            ),
            ServerIdentity(
                server_id="srv-b1",
                base_key="base-b",
                identity_key="alias-b1",
                identity_class="hostname",
                canonical_server_id="canonical-b",
                rule="exact-host",
            ),
            ServerIdentity(
                server_id="srv-b2",
                base_key="base-b",
                identity_key="alias-b2",
                identity_class="package",
                canonical_server_id="canonical-b",
                rule="exact-host",
            ),
            ServerIdentity(
                server_id="srv-u1",
                base_key="base-u",
                identity_key="alias-u1",
                identity_class="hostname",
                canonical_server_id="srv-u1",
                rule="exact-host",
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
    response = client.get("/api/identity/canonical-clusters")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "total_rows",
        "canonical_roots",
        "clusters",
        "unclustered_rows",
    }, body
    assert body["total_rows"] == 6, body
    assert body["canonical_roots"] == 2, body
    assert body["unclustered_rows"] == 1, body
    assert sorted(cluster["member_count"] for cluster in body["clusters"]) == [2, 3], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, ServerIdentity

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            McpServerRegistry(server_id="srv-1", name="Server One"),
            McpServerRegistry(server_id="srv-2", name="Server Two"),
            McpServerRegistry(server_id="srv-3", name="Server Three"),
            McpServerRegistry(server_id="srv-4", name="Server Four"),
        ]
    )
    s.add_all(
        [
            ServerIdentity(
                server_id="srv-1",
                base_key="base-1",
                identity_key="identity-1",
                identity_class="class-a",
                canonical_server_id="srv-1",
                rule="exact",
            ),
            ServerIdentity(
                server_id="srv-2",
                base_key="base-2",
                identity_key="identity-2",
                identity_class="class-a",
                canonical_server_id="srv-1",
                rule="alias",
            ),
            ServerIdentity(
                server_id="srv-3",
                base_key="base-3",
                identity_key="identity-3",
                identity_class="class-b",
                canonical_server_id="srv-3",
                rule="exact",
            ),
            ServerIdentity(
                server_id="srv-4",
                base_key="base-4",
                identity_key="identity-4",
                identity_class="class-b",
                canonical_server_id="srv-2",
                rule="alias",
            ),
        ]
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
    if not any(
        getattr(route, "path", None) == "/api/identity/canonical-divergence"
        for route in app.routes
    ):
        app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/identity/canonical-divergence")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["divergent_total"] == 2, body
    assert {"identity_class": "class-a", "count": 1} in body["by_identity_class"], body
    assert len(body["sample"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
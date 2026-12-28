"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity).

Run:  python -m services.staged.identity_class_distribution.contract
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
                server_id="srv1",
                base_key="base-a",
                identity_key="shared-key",
                identity_class="shared",
                canonical_server_id="canonical-a",
                rule="rule-a",
            ),
            ServerIdentity(
                server_id="srv2",
                base_key="base-b",
                identity_key="shared-key",
                identity_class="shared",
                canonical_server_id="canonical-b",
                rule="rule-b",
            ),
            ServerIdentity(
                server_id="srv3",
                base_key="base-c",
                identity_key="second-key",
                identity_class="second",
                canonical_server_id="canonical-c",
                rule="rule-c",
            ),
            ServerIdentity(
                server_id="srv4",
                base_key="base-d",
                identity_key="third-key",
                identity_class="third",
                canonical_server_id="canonical-d",
                rule="rule-d",
            ),
        ]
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
    response = client.get("/api/identity/classes")
    assert response.status_code == 200, response.text

    body = response.json()
    classes = body["classes"]
    assert len(classes) >= 3, body

    shared = next(item for item in classes if item["identity_class"] == "shared")
    assert shared["server_count"] == 2, body
    assert shared["distinct_identity_keys"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
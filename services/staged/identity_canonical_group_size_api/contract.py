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
                server_id="s1",
                base_key="base-1",
                identity_key="identity-1",
                identity_class="class-1",
                canonical_server_id="canon-1",
                rule="rule-1",
            ),
            ServerIdentity(
                server_id="s2",
                base_key="base-2",
                identity_key="identity-2",
                identity_class="class-1",
                canonical_server_id="canon-1",
                rule="rule-1",
            ),
            ServerIdentity(
                server_id="s3",
                base_key="base-3",
                identity_key="identity-3",
                identity_class="class-2",
                canonical_server_id="canon-2",
                rule="rule-2",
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
    response = client.get("/api/identity/canonical-group-size")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["canonical_count"] == 2, body
    assert body["largest_group"] == 2, body

    canon_1 = next(
        group
        for group in body["groups"]
        if group["canonical_server_id"] == "canon-1"
    )
    assert set(canon_1["member_server_ids"]) == {"s1", "s2"}, canon_1
    assert canon_1["member_count"] == 2, canon_1
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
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
                server_id="srv-1",
                base_key="shared-base",
                canonical_server_id="canonical-1",
                identity_class="alias",
                identity_key="identity-1",
                rule="explicit",
            ),
            ServerIdentity(
                server_id="srv-2",
                base_key="shared-base",
                canonical_server_id="canonical-2",
                identity_class="alias",
                identity_key="identity-2",
                rule="explicit",
            ),
            ServerIdentity(
                server_id="srv-3",
                base_key="other-base",
                canonical_server_id="canonical-1",
                identity_class="alias",
                identity_key="identity-3",
                rule="explicit",
            ),
            ServerIdentity(
                server_id="srv-4",
                base_key="missing-base",
                canonical_server_id="",
                identity_class="alias",
                identity_key="identity-4",
                rule="explicit",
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
    response = client.get("/api/identity/canonical-conflicts")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_rows"] == 4, body
    assert body["missing_canonical_count"] == 1, body
    assert len(body["base_key_conflicts"]) == 1, body
    base_conflict = body["base_key_conflicts"][0]
    assert base_conflict["base_key"] == "shared-base", body
    assert set(base_conflict["canonical_server_ids"]) == {
        "canonical-1",
        "canonical-2",
    }, body
    assert base_conflict["server_count"] == 2, body

    assert len(body["alias_conflicts"]) == 1, body
    alias_conflict = body["alias_conflicts"][0]
    assert alias_conflict["canonical_server_id"] == "canonical-1", body
    assert set(alias_conflict["server_ids"]) == {"srv-1", "srv-3"}, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
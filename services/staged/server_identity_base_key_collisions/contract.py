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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        ServerIdentity(
            server_id="srv1",
            base_key="k1",
            identity_key="id1",
            identity_class="class1",
            canonical_server_id="canonical1",
            rule="rule1",
        )
    )
    s.add(
        ServerIdentity(
            server_id="srv2",
            base_key="k1",
            identity_key="id2",
            identity_class="class2",
            canonical_server_id="canonical2",
            rule="rule2",
        )
    )
    s.add(
        ServerIdentity(
            server_id="srv3",
            base_key="k2",
            identity_key="id3",
            identity_class="class3",
            canonical_server_id="canonical3",
            rule="rule3",
        )
    )
    s.add(
        ServerIdentity(
            server_id="srv4",
            base_key="k3",
            identity_key="id4",
            identity_class="class4",
            canonical_server_id="canonical4",
            rule="rule4",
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

    c = TestClient(app)
    r = c.get("/api/identity/base-key-collisions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_identity_rows"] == 4, body
    assert body["collision_base_key_count"] == 1, body
    assert len(body["collision_base_keys"]) == 1, body
    collision = body["collision_base_keys"][0]
    assert collision["base_key"] == "k1", body
    assert collision["distinct_server_count"] == 2, body
    assert set(collision["server_ids"]) == {"srv1", "srv2"}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
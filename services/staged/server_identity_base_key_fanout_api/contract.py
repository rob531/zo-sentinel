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

    session = TestingSession()
    session.add_all(
        [
            ServerIdentity(
                server_id="srv-acme-1",
                base_key="acme:*",
                identity_key="acme:one",
                identity_class="company",
                canonical_server_id="acme",
                rule="exact",
            ),
            ServerIdentity(
                server_id="srv-acme-2",
                base_key="acme:*",
                identity_key="acme:two",
                identity_class="company",
                canonical_server_id="acme",
                rule="exact",
            ),
            ServerIdentity(
                server_id="srv-unique-1",
                base_key="unique:*",
                identity_key="unique:one",
                identity_class="company",
                canonical_server_id="unique",
                rule="exact",
            ),
            ServerIdentity(
                server_id="srv-unique-2",
                base_key="other:*",
                identity_key="other:one",
                identity_class="company",
                canonical_server_id="other",
                rule="exact",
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
    response = client.get("/api/identity/base-key-fanout", params={"min_group": 2})
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["min_group"] == 2, body
    assert body["total_groups"] == 1, body
    assert len(body["groups"]) == 1, body

    group = body["groups"][0]
    assert group["base_key"] == "acme:*", body
    assert group["identity_class"] == "company", body
    assert group["canonical_server_id"] == "acme", body
    assert group["member_count"] == 2, body
    assert len(group["server_ids"]) == 2, body
    assert group["server_ids"] == sorted(group["server_ids"]), body
    assert body["total_servers"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
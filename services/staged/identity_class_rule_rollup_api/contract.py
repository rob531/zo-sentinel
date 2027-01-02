"""Acceptance self-test for the identity class rule rollup API."""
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
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            ServerIdentity(
                server_id="server-1",
                base_key="base-1",
                identity_key="identity-1",
                identity_class="class-a",
                canonical_server_id="canonical-1",
                rule="rule-one",
            ),
            ServerIdentity(
                server_id="server-2",
                base_key="base-2",
                identity_key="identity-2",
                identity_class="class-a",
                canonical_server_id="canonical-1",
                rule="rule-one",
            ),
            ServerIdentity(
                server_id="server-3",
                base_key="base-3",
                identity_key="identity-3",
                identity_class="class-a",
                canonical_server_id="canonical-2",
                rule="rule-one",
            ),
            ServerIdentity(
                server_id="server-4",
                base_key="base-4",
                identity_key="identity-4",
                identity_class="class-b",
                canonical_server_id="canonical-3",
                rule="rule-two",
            ),
            ServerIdentity(
                server_id="server-5",
                base_key="base-5",
                identity_key="identity-5",
                identity_class="class-b",
                canonical_server_id="canonical-4",
                rule="rule-two",
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/identity/class-rollup")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_servers"] == 5, body
    assert body["total_classes"] == 2, body

    known_group = next(
        group
        for group in body["classes"]
        if group["identity_class"] == "class-a" and group["rule"] == "rule-one"
    )
    assert known_group["row_count"] == 3, body
    assert known_group["distinct_canonical"] == 2, body
    assert known_group["distinct_servers"] == 3, body

    class_totals = {item["identity_class"] for item in body["class_totals"]}
    assert "class-a" in class_totals, body
    assert "class-b" in class_totals, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)